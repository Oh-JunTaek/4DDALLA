"""데이터 이용 정책의 공통 판정 — 저장(write)과 조회(read)가 공유.

`StoreStorage`(저장 게이트)와 `app.storage.read`(표시 게이트)는 서로 다른
경계지만 "현재 시점에 (공급자, 데이터셋, 목적)에 적용 가능한 권위 정책
버전이 무엇이고 그 목적이 허용되는가"라는 판정 규칙이 같아야 한다. 한 곳에
모으므로서 저장과 표시가 갈라지거나, 과거 허용 버전으로 회귀하거나, 공급자
상태·만료·모호성을 다르게 취급하는 일을 막는다.

규칙(기본 차단):
- 공급자 행이 존재·정확하고 ``status == ACTIVE`` 여야 한다;
- 데이터셋 범위(공급자 공통 ``NULL`` / 특정 식별자)와 적용창
  (``effective_from``/``effective_to``, 경계 포함-배타)을 현재 시점 기준으로
  통과한 버전만 후보다; 만료·미래 효력은 근거가 아니다;
- 통과한 (데이터셋 범위, policy_version)이 둘 이상이면 모호성 차단;
- 목적 행이 없거나 명시적으로 False면 기본 거부(다른 목적 허용이 추정을
  뚫지 않는다).

판정은 결정값 `(policy_id, reason)` 이며 이유 코드는 비밀정보를 담지 않는다.
이 모듈은 저장·표시 판정만 담당하며 실제 수집 권한/목적 적합성 판단을
대신하지 않는다(그 상위 게이트는 호출자·등록된 정책 근거의 몫).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.contracts.enums import DataUseRights, PolicyPurpose
from app.db import models

__all__ = [
    "APPLICABLE_PROVIDER_STATUS",
    "SKIP_POLICY_AMBIGUOUS",
    "SKIP_POLICY_DENIED",
    "SKIP_POLICY_UNAVAILABLE",
    "SKIP_PROVIDER",
    "SKIP_PROVIDER_AMBIGUOUS",
    "SKIP_PROVIDER_INACTIVE",
    "ApplicablePolicy",
    "load_applicable_policies",
    "resolve_policy",
    "resolve_provider_purpose",
    "resolve_provider_rights",
    "resolve_purpose",
]

#: 공급자 레지스터 상태 중 "등록·활성" 값.
APPLICABLE_PROVIDER_STATUS = "ACTIVE"

# 안정성 코드(구조화; 민감정보 없음). ``app.storage.service`` 가 기존 이름으로
# 재노출해 하위 호환을 유지한다.
SKIP_PROVIDER = "provider.unregistered"
SKIP_PROVIDER_INACTIVE = "provider.inactive"
SKIP_PROVIDER_AMBIGUOUS = "provider.ambiguous"
SKIP_POLICY_UNAVAILABLE = "policy.unavailable"
SKIP_POLICY_AMBIGUOUS = "policy.ambiguous"
SKIP_POLICY_DENIED = "policy.purpose_denied"


@dataclass(frozen=True, slots=True)
class ApplicablePolicy:
    """적용 가능한 정책 버전 하나의 판정 입력(범위·적용창은 호출자가 확정)."""

    policy_id: UUID
    dataset_identifier: str | None
    policy_version: int
    purposes: tuple[tuple[str, bool], ...]


def load_applicable_policies(
    session: Session,
    *,
    provider_id: UUID,
    dataset_identifier: str | None,
    at: datetime,
) -> list[ApplicablePolicy]:
    """범위·적용창을 통과한 정책 버전 목록(모호성 판정은 resolve_purpose).

    - 데이터셋 미지정 후보는 공급자 공통 정책만, 지정 후보는 공통+해당
      데이터셋 정책을 본다(다른 데이터셋 권한을 잘못 적용하지 않도록).
    - 적용창: ``effective_from`` 없으면 개방, 있으면 ``<= at``;
      ``effective_to`` 없으면 개방, 있으면 ``> at``.
    - 과거 수집 시각으로 만료 정책을 우회하지 않는다 — 판정 시점 ``at`` 은
      호출자가 명시한다(기본 현재 UTC).
    """
    conditions = [
        models.DataSourcePolicy.provider_id == provider_id,
        or_(
            models.DataSourcePolicy.effective_from.is_(None),
            models.DataSourcePolicy.effective_from <= at,
        ),
        or_(
            models.DataSourcePolicy.effective_to.is_(None),
            models.DataSourcePolicy.effective_to > at,
        ),
    ]
    if dataset_identifier is None:
        conditions.append(models.DataSourcePolicy.dataset_identifier.is_(None))
    else:
        conditions.append(
            or_(
                models.DataSourcePolicy.dataset_identifier.is_(None),
                models.DataSourcePolicy.dataset_identifier == dataset_identifier,
            )
        )
    policies = list(
        session.scalars(select(models.DataSourcePolicy).where(*conditions)).all()
    )
    if not policies:
        return []
    purposes_by_policy: dict[UUID, list[tuple[str, bool]]] = {}
    for policy_id, purpose, allowed in session.execute(
        select(
            models.DataSourcePolicyPurpose.policy_id,
            models.DataSourcePolicyPurpose.purpose,
            models.DataSourcePolicyPurpose.allowed,
        ).where(
            models.DataSourcePolicyPurpose.policy_id.in_(
                [policy.id for policy in policies]
            )
        )
    ).all():
        purposes_by_policy.setdefault(policy_id, []).append((purpose, allowed))
    return [
        ApplicablePolicy(
            policy_id=policy.id,
            dataset_identifier=policy.dataset_identifier,
            policy_version=policy.policy_version,
            purposes=tuple(sorted(purposes_by_policy.get(policy.id, ()))),
        )
        for policy in policies
    ]


def resolve_purpose(
    policies: Sequence[ApplicablePolicy], purpose: PolicyPurpose
) -> tuple[UUID | None, str | None]:
    """적용 가능한 정책 목록에서 목적 허용 정책 확정(순수 함수, DB-free).

    - 빈 목록 → (None, ``policy.unavailable``): 적용 가능 정책 없음
      (만료·미래 효력·범위 불일치·공급자 문제 등).
    - 서로 다른 (데이터셋 범위, 버전)이 동시에 적용 가능하거나, 같은
      범위·버전이라도 적용 가능한 정책 행이 둘 이상이면 (None,
      ``policy.ambiguous``): 식별 모호성이 있으면 버전 충돌 여부와 관계없이
      기본 차단한다. 두 행은 같은 (provider, dataset, version)의 UNIQUE
      제약 아래에서는 발생할 수 없지만, 손상된 상태나 여러 개의 ID를
      주입한 호출자에 대해서도 보수적으로 닫아야 한다.
    - 단일 버전: 목적 행이 명시 True면 (id, None), False거나 행 부재
      (기본 거부)면 (None, ``policy.purpose_denied``).
    """
    if not policies:
        return None, SKIP_POLICY_UNAVAILABLE
    signatures = {
        (policy.dataset_identifier, policy.policy_version) for policy in policies
    }
    policy_ids = {policy.policy_id for policy in policies}
    if len(signatures) > 1 or len(policy_ids) > 1:
        return None, SKIP_POLICY_AMBIGUOUS
    purposes = dict(policies[0].purposes)
    if purposes.get(purpose.value) is True:
        return policies[0].policy_id, None
    return None, SKIP_POLICY_DENIED


def resolve_provider_purpose(
    session: Session,
    *,
    provider_code: str,
    dataset_identifier: str | None,
    purpose: PolicyPurpose,
    at: datetime,
) -> tuple[UUID | None, str | None]:
    """공급자 상태 + 정책 범위·적용창과 단일 목적을 함께 판정한다.

    ``resolve_provider_rights``의 STORAGE 전용 판정과 동일한 공급자 게이트를
    재사용하지만, 목적은 호출자가 지정한다. 반환값은 ``(policy_id, None)``이면
    허용, ``(None, reason)``이면 기본 차단이다.
    """
    rows = session.execute(
        select(models.DataSource.id, models.DataSource.status).where(
            models.DataSource.provider_code == provider_code
        )
    ).all()
    if not rows:
        return None, SKIP_PROVIDER
    if len(rows) > 1:
        return None, SKIP_PROVIDER_AMBIGUOUS
    if rows[0][1] != APPLICABLE_PROVIDER_STATUS:
        return None, SKIP_PROVIDER_INACTIVE
    return resolve_policy(
        session,
        provider_id=rows[0][0],
        dataset_identifier=dataset_identifier,
        at=at,
        purpose=purpose,
    )


def resolve_provider_rights(
    session: Session,
    *,
    provider_code: str,
    dataset_identifier: str | None,
    at: datetime,
) -> DataUseRights:
    """Resolve a provider-level storage declaration from the registered policy.

    The provider layer must not invent a right. This helper asks the same
    authoritative gate as ``StoreStorage`` whether a single ACTIVE provider with
    exactly one applicable STORAGE permission exists at ``at``. The returned
    value is only a candidate declaration; the storage service rechecks the
    policy and the candidate's own gate before persisting anything.
    """
    _, reason = resolve_provider_purpose(
        session,
        provider_code=provider_code,
        dataset_identifier=dataset_identifier,
        purpose=PolicyPurpose.STORAGE,
        at=at,
    )
    if reason is None:
        return DataUseRights.STORE_ALLOWED
    return DataUseRights.UNKNOWN


def resolve_policy(
    session: Session,
    *,
    provider_id: UUID,
    dataset_identifier: str | None,
    at: datetime,
    purpose: PolicyPurpose,
) -> tuple[UUID | None, str | None]:
    """(공급자 상태 + 범위·적용창 + 목적) 공통 권리 판정.

    공급자 미등록/모호/비활성은 정책 질의 전에 차단된다. 반환 `(policy_id,
    None)` = 허용, `(None, reason)` = 기본 차단.
    """
    rows = session.execute(
        select(models.DataSource.id, models.DataSource.status).where(
            models.DataSource.id == provider_id
        )
    ).all()
    if not rows:
        return None, SKIP_PROVIDER
    if len(rows) > 1:  # PK 전제; 위반 시 보수적 차단
        return None, SKIP_PROVIDER_AMBIGUOUS
    if rows[0][1] != APPLICABLE_PROVIDER_STATUS:
        return None, SKIP_PROVIDER_INACTIVE
    return resolve_purpose(
        load_applicable_policies(
            session,
            provider_id=provider_id,
            dataset_identifier=dataset_identifier,
            at=at,
        ),
        purpose,
    )

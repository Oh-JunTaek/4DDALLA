"""Store storage service: rights-gated, idempotent persistence of discovery results.

P2-STORE-05 §9 구현. 저장 경계:

- 권리 게이트: 호출 시점 기준으로 공급자·데이터셋 정책의 목적별 허용
  (``STORAGE``)을 확인하고, 미확인·비활성·만료 정책은 차단(기본 차단)한다.
  공급자 선언(``DataUseRights``)과 서버 정책 판정은 별개이며, 정책만 저장을
  허용한다.
- 최초 등록/멱등 갱신: 공급자 외부 ID 기준으로 기존 참조를 조회해, 없으면
  매장(``stores``) 골격 + 참조 + 관측을 만든다(최초 등록). 있으면 참조의
  ``last_seen_at``을 갱신하고 새 관측행을 덧붙인다(같은 배치 재처리는
  ``(batch_id, ref_id)`` 유일키로 무변경).
- 이력 보존: 허용 관측값(표시명/업종/좌표/수집시각/공급자 기준일)은
  ``place_observations``에 행으로 남는다. 자동 병합·브랜드 확정·미소출 폐업
  처리 없음. 주소 등 현행 후보 계약이 나르지 않는 필드는 스키마 컬럼만
  준비되어 있고 값 공급은 계약 확장 승인 후(설계 문서 참조).
- 트랜잭션: 한 ``store()`` 호출의 저장·참조 갱신은 단일 트랜잭션(기본 커밋;
  ``commit=False``면 호출자 경계에 맡기고 flush만).
- 부분 실패: 후보 단위 예상 실패는 결과 보고서로 분리하고 계속한다. 커밋
  실패는 롤백 후 예외로 올린다.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import exists, or_, select
from sqlalchemy.orm import Session

from app.contracts.enums import ObservationSource, PolicyPurpose
from app.db import models
from app.discovery.contracts import StoreDiscoveryResult

__all__ = [
    "ERROR_PERSIST",
    "SKIP_PROVIDER",
    "SKIP_PROVIDER_INACTIVE",
    "SKIP_RIGHTS",
    "SaveDisposition",
    "SaveReport",
    "StoreStorage",
    "plan_candidate",
]

_STORAGE_PURPOSE = PolicyPurpose.STORAGE.value

# 안정성 코드(구조화; 민감정보 없음)
SKIP_RIGHTS = "rights.unconfirmed"
SKIP_PROVIDER = "provider.unregistered"
SKIP_PROVIDER_INACTIVE = "provider.inactive"
ERROR_PERSIST = "persist.failed"


class SaveDisposition:
    """후보별 저장 판정(문자열 상수; DB 상태와 무관한 결정값)."""

    CREATED = "CREATED"  # 신규 매장(골격)+참조+관측
    UPDATED = "UPDATED"  # 기존 참조 갱신(+새 관측)
    UNCHANGED = "UNCHANGED"  # 같은 배치 재처리(무변경)
    SKIPPED = "SKIPPED"  # 저장하지 않음(사유 동반)


@dataclass(frozen=True, slots=True)
class CandidatePlan:
    disposition: str
    skip_reason: str | None = None


def plan_candidate(
    *,
    ref_store_id: str | None,
    storage_allowed: bool,
    observation_exists: bool = False,
) -> CandidatePlan:
    """후보 1건의 저장 계획(순수 함수 — DB-free 테스트 대상).

    - 저장 권한이 없으면 차단(사유 rights.unconfirmed) — 미확인을 해제로
      해석하지 않는다.
    - 참조 없음 → 신규 매장 등록 대상.
    - 참조 있음 + 같은 배치 관측 이미 있음 → 멱등 무변경.
    - 참조 있음 → 갱신(참조 last_seen + 새 관측).
    """
    if not storage_allowed:
        return CandidatePlan(SaveDisposition.SKIPPED, SKIP_RIGHTS)
    if ref_store_id is None:
        return CandidatePlan(SaveDisposition.CREATED)
    if observation_exists:
        return CandidatePlan(SaveDisposition.UNCHANGED)
    return CandidatePlan(SaveDisposition.UPDATED)


@dataclass(frozen=True, slots=True)
class CandidateOutcome:
    candidate_id: UUID
    provider_id: str
    external_id: str
    disposition: str
    store_id: str | None = None
    skip_reason: str | None = None
    error_code: str | None = None


@dataclass(frozen=True, slots=True)
class SaveReport:
    batch_id: str
    outcomes: tuple[CandidateOutcome, ...] = field(default_factory=tuple)
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    skipped: int = 0

    @property
    def persisted(self) -> int:
        return self.created + self.updated


class StoreStorage:
    """저장 서비스 — 세션 단위 트랜잭션 처리.

    호출자(배치 러너/테스트)는 검증된 ``StoreDiscoveryResult``와 배치 메타를
    넘긴다; 공급자 행·정책 행은 여전히 별도 등록 절차로 관리된다.
    """

    def __init__(self, session: Session) -> None:
        self._session = session

    # -- 조회 seam ----------------------------------------------------------

    def _provider_status(self, provider_code: str) -> tuple[UUID | None, str | None]:
        """공급자 코드 → (내부 UUID, 상태). 미등록이면 (None, 사유)."""
        rows = self._session.execute(
            select(models.DataSource.id, models.DataSource.status).where(
                models.DataSource.provider_code == provider_code
            )
        ).all()
        if not rows:
            return None, SKIP_PROVIDER
        if len(rows) > 1:  # UNIQUE(provider_code) 전제; 위반 시 보수적 차단
            return None, "provider.ambiguous"
        return rows[0][0], rows[0][1]

    def _active_policy_id(
        self, provider_id: UUID, at: datetime.datetime
    ) -> UUID | None:
        """적용 가능한 버전 중 STORAGE 허용 정책 id(없으면 None=차단)."""
        row = self._session.execute(
            select(models.DataSourcePolicy.id)
            .join(
                models.DataSourcePolicyPurpose,
                models.DataSourcePolicyPurpose.policy_id == models.DataSourcePolicy.id,
            )
            .where(
                models.DataSourcePolicy.provider_id == provider_id,
                models.DataSourcePolicyPurpose.purpose == _STORAGE_PURPOSE,
                models.DataSourcePolicyPurpose.allowed.is_(True),
                or_(
                    models.DataSourcePolicy.effective_from.is_(None),
                    models.DataSourcePolicy.effective_from <= at,
                ),
                or_(
                    models.DataSourcePolicy.effective_to.is_(None),
                    models.DataSourcePolicy.effective_to > at,
                ),
            )
            .order_by(models.DataSourcePolicy.policy_version.desc())
            .limit(1)
        ).first()
        return row[0] if row else None

    def _existing_store(self, provider_id: UUID, external_id: str) -> UUID | None:
        row = self._session.execute(
            select(models.ProviderPlaceRef.store_id).where(
                models.ProviderPlaceRef.provider_id == provider_id,
                models.ProviderPlaceRef.external_id == external_id,
            )
        ).first()
        return row[0] if row else None

    def _existing_ref(
        self, provider_id: UUID, external_id: str
    ) -> models.ProviderPlaceRef:
        return self._session.execute(
            select(models.ProviderPlaceRef).where(
                models.ProviderPlaceRef.provider_id == provider_id,
                models.ProviderPlaceRef.external_id == external_id,
            )
        ).scalar_one()

    def _observation_exists(self, batch_id: str, ref_id: UUID) -> bool:
        return (
            self._session.execute(
                select(
                    exists().where(
                        models.PlaceObservation.batch_id == batch_id,
                        models.PlaceObservation.ref_id == ref_id,
                    )
                )
            ).scalar()
            is True
        )

    # -- 저장 ----------------------------------------------------------------

    def store(
        self,
        result: StoreDiscoveryResult,
        *,
        batch_id: str,
        collected_at: datetime.datetime,
        source: ObservationSource = ObservationSource.OFFICIAL_API,
        commit: bool = True,
    ) -> SaveReport:
        """후보들을 저장/갱신하고 결과 보고서를 돌려준다.

        기본 단일 트랜잭션: 허용분은 저장/갱신되고, 후보 단위 예상 실패는
        보고서로 분리한다. 커밋 실패 시 롤백하고 예외를 올린다.
        """
        if not batch_id.strip():
            raise ValueError("batch_id must not be blank")
        if collected_at.tzinfo is None or collected_at.utcoffset() is None:
            raise ValueError("collected_at must be timezone-aware")

        outcomes: list[CandidateOutcome] = []
        # 공급자 단위 권리 캐시: (내부 UUID | None, 허용, 차단 사유 | None)
        rights_cache: dict[str, tuple[UUID | None, bool, str | None]] = {}

        def rights_for(provider_code: str) -> tuple[UUID | None, bool, str | None]:
            if provider_code not in rights_cache:
                provider_id, status = self._provider_status(provider_code)
                if provider_id is None:
                    rights_cache[provider_code] = (None, False, status)
                elif status != "ACTIVE":
                    rights_cache[provider_code] = (
                        provider_id,
                        False,
                        SKIP_PROVIDER_INACTIVE,
                    )
                else:
                    allowed = (
                        self._active_policy_id(provider_id, collected_at) is not None
                    )
                    rights_cache[provider_code] = (
                        provider_id,
                        allowed,
                        None if allowed else SKIP_RIGHTS,
                    )
            return rights_cache[provider_code]

        for candidate in result.candidates:
            for ref in candidate.provider_refs:
                try:
                    provider_id, allowed, skip_reason = rights_for(ref.provider_id)
                    if not allowed or provider_id is None:
                        outcomes.append(
                            CandidateOutcome(
                                candidate_id=candidate.candidate_id,
                                provider_id=ref.provider_id,
                                external_id=ref.external_id,
                                disposition=SaveDisposition.SKIPPED,
                                skip_reason=skip_reason,
                            )
                        )
                        continue
                    store_id = self._existing_store(provider_id, ref.external_id)
                    ref_row = (
                        self._existing_ref(provider_id, ref.external_id)
                        if store_id is not None
                        else None
                    )
                    observation_exists = (
                        ref_row is not None
                        and self._observation_exists(batch_id, ref_row.id)
                    )
                    if store_id is None:
                        plan = plan_candidate(ref_store_id=None, storage_allowed=True)
                        store = models.Store()
                        self._session.add(store)
                        self._session.flush()
                        ref_row = models.ProviderPlaceRef(
                            provider_id=provider_id,
                            external_id=ref.external_id,
                            store_id=store.id,
                            first_seen_at=collected_at,
                            last_seen_at=collected_at,
                        )
                        store_id = store.id
                    else:
                        plan = plan_candidate(
                            ref_store_id=str(store_id),
                            storage_allowed=True,
                            observation_exists=observation_exists,
                        )
                        if plan.disposition == SaveDisposition.UNCHANGED:
                            outcomes.append(
                                CandidateOutcome(
                                    candidate_id=candidate.candidate_id,
                                    provider_id=ref.provider_id,
                                    external_id=ref.external_id,
                                    disposition=SaveDisposition.UNCHANGED,
                                    store_id=str(store_id),
                                )
                            )
                            continue
                        ref_row.last_seen_at = max(ref_row.last_seen_at, collected_at)
                    self._session.add(ref_row)
                    self._session.flush()
                    policy_id = self._active_policy_id(provider_id, collected_at)
                    if policy_id is None:  # 조회 사이 권리 소실 — 보수적 차단
                        outcomes.append(
                            CandidateOutcome(
                                candidate_id=candidate.candidate_id,
                                provider_id=ref.provider_id,
                                external_id=ref.external_id,
                                disposition=SaveDisposition.SKIPPED,
                                skip_reason=SKIP_RIGHTS,
                            )
                        )
                        continue
                    self._session.add(
                        models.PlaceObservation(
                            ref_id=ref_row.id,
                            batch_id=batch_id,
                            source=source.value,
                            policy_id=policy_id,
                            collected_at=collected_at,
                            provider_stated_at=candidate.collected_at,
                            display_name=candidate.display_name,
                            category=candidate.source_category,
                            latitude=candidate.latitude,
                            longitude=candidate.longitude,
                        )
                    )
                    outcomes.append(
                        CandidateOutcome(
                            candidate_id=candidate.candidate_id,
                            provider_id=ref.provider_id,
                            external_id=ref.external_id,
                            disposition=plan.disposition,
                            store_id=str(store_id),
                        )
                    )
                except Exception:  # noqa: BLE001 - 후보 단위 격리; 메시지 미포함
                    outcomes.append(
                        CandidateOutcome(
                            candidate_id=candidate.candidate_id,
                            provider_id=ref.provider_id,
                            external_id=ref.external_id,
                            disposition=SaveDisposition.SKIPPED,
                            error_code=ERROR_PERSIST,
                        )
                    )

        if commit:
            try:
                self._session.commit()
            except Exception:
                self._session.rollback()
                raise
        else:
            self._session.flush()

        return SaveReport(
            batch_id=batch_id,
            outcomes=tuple(outcomes),
            created=sum(o.disposition == SaveDisposition.CREATED for o in outcomes),
            updated=sum(o.disposition == SaveDisposition.UPDATED for o in outcomes),
            unchanged=sum(o.disposition == SaveDisposition.UNCHANGED for o in outcomes),
            skipped=sum(o.disposition == SaveDisposition.SKIPPED for o in outcomes),
        )

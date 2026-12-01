"""Store storage service: rights-gated, idempotent persistence of discovery results.

P2-STORE-05 §9 구현 + PART A.3/A.4/A.5 수용 조건. 저장 경계는 다음과 같이
서로 다른 판정을 겹친다(하나라도 통과 못하면 저장하지 않음, 기본 차단):

1. 후보 권리 게이트: ``StoreCandidate.data_use``가 ``STORE_ALLOWED``여야 한다.
   ``DISPLAY_ONLY``·``UNKNOWN`` 후보는 이 게이트에서 차단되며 서버 정책으로
   해제되지 않는다.
2. 공급자 레지스터: ``provider_code``가 정확히 하나 등록되어 있고 상태가
   ``ACTIVE``.
3. 서버 정책: 후보의 데이터셋 식별자와 호출 시점(``processed_at``, 기본 현재
   UTC)에 적용 가능한 권위 있는 버전을 먼저 확정한 뒤 목적별(``STORAGE``)
   허용을 검사한다.
   - 범위: 공급자 공통(``dataset_identifier IS NULL``)과 데이터셋 개별
     (후보 ``dataset_identifier``와 일치) 정책을 구분한다. 동일 공급자의 다른
     데이터셋 권한을 잘못 적용하지 않는다.
   - 적용 창: ``effective_from`` 없으면 개방, 있으면 ``<= at``; ``effective_to``
     없으면 개방, 있으면 ``> at``. 만료·미래 효력 정책은 근거가 아니다.
   - 유사 적용 정책(데이터셋 범위·버전)이 복수면 식별 모호성으로 차단한다.
   - 금지/미확인이면 차단하며 과거 허용 버전으로 돌아가지 않는다.
- 실제 처리 시각(``processed_at``)과 수집 시각(``collected_at``)을 분리한다:
  정책 판정은 처리 시각 기준이고, 과거 수집 시각으로 만료 정책을 우회할 수 없다.

저장·멱등: 공급자 외부 ID 기준 기존 참조 조회 → 없으면 매장 골격+참조+관측
(최초 등록), 있으면 참조의 ``last_seen_at`` 갱신과 새 관측(다른 배치) 또는 무변경
(같은 배치 ``(batch_id, ref_id)``). 동일 콘텐츠 재처리·워커 재시도 중복을 막고,
자동 병합·브랜드 확정·미소출 폐업 처리를 하지 않는다.

트랜잭션: 후보별 SAVEPOINT(또는 동등 격리). 후보 실패 시 그 후보가 만든 매장·참조·
관측만 롤백되고 정상 후보는 계속된다. flush 실패도 후보 경계 안에서 처리한다.
``UNIQUE`` 충돌·권한 차단 후 고아 행 금지. 최종 커밋 실패는 롤백 후 예외이며
``commit=False``는 미커밋(flush only)임을 docstring/리포트로 명확히 한다.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.contracts.enums import DataUseRights, ObservationSource, PolicyPurpose
from app.db import models
from app.discovery.contracts import (
    ProviderPlaceRef,
    StoreCandidate,
    StoreDiscoveryResult,
)
from app.storage import policy as _policy

__all__ = [
    "ERROR_PERSIST",
    "SKIP_CANDIDATE_DISPLAY_ONLY",
    "SKIP_CANDIDATE_NOT_STORABLE",
    "SKIP_CANDIDATE_UNCONFIRMED",
    "SKIP_POLICY_AMBIGUOUS",
    "SKIP_POLICY_DENIED",
    "SKIP_POLICY_UNAVAILABLE",
    "SKIP_PROVIDER",
    "SKIP_PROVIDER_AMBIGUOUS",
    "SKIP_PROVIDER_INACTIVE",
    "SKIP_RIGHTS",
    "CandidateOutcome",
    "CandidatePlan",
    "SaveDisposition",
    "SaveReport",
    "StoreStorage",
    "plan_candidate",
    "select_storage_policy",
]

# 안정성 코드(구조화; 민감정보 없음)
SKIP_RIGHTS = "rights.unconfirmed"  # 레거시 상수: 계획 함수 차단 사유와 호환
SKIP_CANDIDATE_UNCONFIRMED = "rights.candidate_unconfirmed"
SKIP_CANDIDATE_DISPLAY_ONLY = "rights.candidate_display_only"
SKIP_CANDIDATE_NOT_STORABLE = "rights.candidate_not_storable"
ERROR_PERSIST = "persist.failed"

# 재노출(호환): 정의는 ``app.storage.policy`` (단일 진실원).
SKIP_POLICY_UNAVAILABLE = _policy.SKIP_POLICY_UNAVAILABLE
SKIP_POLICY_AMBIGUOUS = _policy.SKIP_POLICY_AMBIGUOUS
SKIP_POLICY_DENIED = _policy.SKIP_POLICY_DENIED
SKIP_PROVIDER = _policy.SKIP_PROVIDER
SKIP_PROVIDER_INACTIVE = _policy.SKIP_PROVIDER_INACTIVE
SKIP_PROVIDER_AMBIGUOUS = _policy.SKIP_PROVIDER_AMBIGUOUS

#: 호환 별칭 — 이제 판정 단일 진실원은 ``app.storage.policy``.
_ApplicablePolicy = _policy.ApplicablePolicy


def select_storage_policy(
    policies: Sequence[_ApplicablePolicy],
) -> tuple[UUID | None, str | None]:
    """저장 허용 정책 확정(호환 래퍼). 판정은 ``policy.resolve_purpose``.

    - 빈 목록 → (None, ``policy.unavailable``).
    - 서로 다른 (데이터셋 범위, 버전) 동시 적용 → 모호성 차단.
    - 단일 버전: ``STORAGE`` 명시 True면 (id, None), False·행 부재면 거부.
    """
    return _policy.resolve_purpose(policies, PolicyPurpose.STORAGE)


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
    """참조/관측 차원의 순수 계획 함수(DB-free).

    권리(후보·공급자·정책) 판정은 ``StoreStorage.store``가 별도로 수행하며
    이 함수는 그 결과를 ``storage_allowed``로 받는다. 미확인을 해제로 해석하지
    않는다.

    - 저장 권한 없음 → 차단(사유 rights.unconfirmed) — 미확인을 해제로 해석하지 않는다.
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
    """저장 서비스 — 후보 단위 SAVEPOINT + 세션 단위 최종 커밋.

    호출자(배치 러너/테스트)는 검증된 ``StoreDiscoveryResult``와 배치 메타를
    넘긴다; 공급자/정책 행은 여전히 별도 등록 절차로 관리된다.
    """

    def __init__(self, session: Session) -> None:
        self._session = session

    # -- 조회 seam ----------------------------------------------------------

    def _provider_status(self, provider_code: str) -> tuple[UUID | None, str | None]:
        """공급자 코드 → (내부 UUID, 차단 사유). 미등록/모호/복수 행 보수 처리."""
        rows = self._session.execute(
            select(models.DataSource.id, models.DataSource.status).where(
                models.DataSource.provider_code == provider_code
            )
        ).all()
        if not rows:
            return None, SKIP_PROVIDER
        if len(rows) > 1:  # UNIQUE(provider_code) 전제; 위반 시 보수적 차단
            return None, SKIP_PROVIDER_AMBIGUOUS
        if rows[0][1] != "ACTIVE":
            return None, SKIP_PROVIDER_INACTIVE
        return rows[0][0], None

    def _applicable_policies(
        self,
        provider_id: UUID,
        dataset_identifier: str | None,
        at: datetime,
    ) -> list[_policy.ApplicablePolicy]:
        """범위·적용창을 통과한 정책 버전 목록(모호성 판정은 resolve_purpose)."""
        return _policy.load_applicable_policies(
            self._session,
            provider_id=provider_id,
            dataset_identifier=dataset_identifier,
            at=at,
        )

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

    @staticmethod
    def _candidate_skip_reason(data_use: DataUseRights) -> str | None:
        if data_use is DataUseRights.STORE_ALLOWED:
            return None
        if data_use is DataUseRights.DISPLAY_ONLY:
            return SKIP_CANDIDATE_DISPLAY_ONLY
        if data_use is DataUseRights.UNKNOWN:
            return SKIP_CANDIDATE_UNCONFIRMED
        return SKIP_CANDIDATE_NOT_STORABLE

    # -- 저장 ----------------------------------------------------------------

    def store(
        self,
        result: StoreDiscoveryResult,
        *,
        batch_id: str,
        collected_at: datetime,
        source: ObservationSource = ObservationSource.OFFICIAL_API,
        commit: bool = True,
        processed_at: datetime | None = None,
    ) -> SaveReport:
        """후보들을 저장/갱신하고 결과 보고서를 돌려준다.

        - 후보별 게이트: 후보 권리(STORE_ALLOWED) + 공급자 ACTIVE + 처리 시점 기준
          적용 정책의 목적별 STORAGE 허용. 차단 시 신규 행을 만들지 않는다.
        - 후보별 SAVEPOINT: 후보 실패(스키마/제약/flush/권한 소실)는 그 후보만
          롤백하고 정상 후보는 계속한다.
        - 커밋 실패 시 롤백 후 예외. ``commit=False``면 세션 경계에 맡기고 flush만
          한다(미커밋).
        """
        if not batch_id.strip():
            raise ValueError("batch_id must not be blank")
        if collected_at.tzinfo is None or collected_at.utcoffset() is None:
            raise ValueError("collected_at must be timezone-aware")
        # 정책 판정은 실제 처리 시각 기준(수집 시각과 분리). 과거 수집 시각으로
        # 만료 정책을 우회하지 않는다. 기본값은 현재 UTC.
        process_time = datetime.now(UTC) if processed_at is None else processed_at
        if process_time.tzinfo is None or process_time.utcoffset() is None:
            raise ValueError("processed_at must be timezone-aware")

        outcomes: list[CandidateOutcome] = []
        # 공급자 단위 레지스트리 캐시: code → (UUID | None, 차단사유 | None)
        provider_cache: dict[str, tuple[UUID | None, str | None]] = {}
        # 정책 캐시: (provider_id, dataset_identifier) → (정책UUID | None, 사유 | None)
        policy_cache: dict[tuple[UUID, str | None], tuple[UUID | None, str | None]] = {}

        def provider_for(code: str) -> tuple[UUID | None, str | None]:
            if code not in provider_cache:
                provider_cache[code] = self._provider_status(code)
            return provider_cache[code]

        def policy_for(
            provider_id: UUID, dataset_identifier: str | None
        ) -> tuple[UUID | None, str | None]:
            key = (provider_id, dataset_identifier)
            if key not in policy_cache:
                policy_cache[key] = _policy.resolve_policy(
                    self._session,
                    provider_id=provider_id,
                    dataset_identifier=dataset_identifier,
                    at=process_time,
                    purpose=PolicyPurpose.STORAGE,
                )
            return policy_cache[key]

        for candidate in result.candidates:
            candidate_skip = self._candidate_skip_reason(candidate.data_use)
            for ref in candidate.provider_refs:
                try:
                    with self._session.begin_nested():
                        outcome = self._store_candidate(
                            candidate,
                            ref,
                            batch_id=batch_id,
                            collected_at=collected_at,
                            source=source,
                            processed_at=process_time,
                            provider_for=provider_for,
                            policy_for=policy_for,
                            candidate_skip=candidate_skip,
                        )
                except Exception:
                    # SAVEPOINT 롤백 후 세션이 비활성이면 정상 후보 계속 불가 → 올린다
                    # (조용한 유실 대신 실패 표면화).
                    if not self._session.is_active:
                        raise
                    outcome = CandidateOutcome(
                        candidate_id=candidate.candidate_id,
                        provider_id=ref.provider_id,
                        external_id=ref.external_id,
                        disposition=SaveDisposition.SKIPPED,
                        error_code=ERROR_PERSIST,
                    )
                outcomes.append(outcome)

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

    def _store_candidate(
        self,
        candidate: StoreCandidate,
        ref: ProviderPlaceRef,
        *,
        batch_id: str,
        collected_at: datetime,
        source: ObservationSource,
        processed_at: datetime,
        provider_for,
        policy_for,
        candidate_skip: str | None,
    ) -> CandidateOutcome:
        """후보자 단위 저장(반드시 SAVEPOINT 안에서 호출)."""
        if candidate_skip is not None:
            return CandidateOutcome(
                candidate_id=candidate.candidate_id,
                provider_id=ref.provider_id,
                external_id=ref.external_id,
                disposition=SaveDisposition.SKIPPED,
                skip_reason=candidate_skip,
            )
        provider_id, skip_reason = provider_for(ref.provider_id)
        if provider_id is None or skip_reason is not None:
            return CandidateOutcome(
                candidate_id=candidate.candidate_id,
                provider_id=ref.provider_id,
                external_id=ref.external_id,
                disposition=SaveDisposition.SKIPPED,
                skip_reason=skip_reason,
            )
        policy_id, policy_skip = policy_for(provider_id, candidate.dataset_identifier)
        if policy_id is None or policy_skip is not None:
            return CandidateOutcome(
                candidate_id=candidate.candidate_id,
                provider_id=ref.provider_id,
                external_id=ref.external_id,
                disposition=SaveDisposition.SKIPPED,
                skip_reason=policy_skip or SKIP_POLICY_UNAVAILABLE,
            )
        candidate_id = candidate.candidate_id
        external_id = ref.external_id
        store_id = self._existing_store(provider_id, external_id)
        observation_exists = False
        if store_id is None:
            store = models.Store()
            self._session.add(store)
            self._session.flush()
            ref_row = models.ProviderPlaceRef(
                provider_id=provider_id,
                external_id=external_id,
                store_id=store.id,
                first_seen_at=collected_at,
                last_seen_at=collected_at,
            )
            self._session.add(ref_row)
            self._session.flush()
            store_id = store.id
            disposition = SaveDisposition.CREATED
        else:
            ref_row = self._existing_ref(provider_id, external_id)
            observation_exists = self._observation_exists(batch_id, ref_row.id)
            if observation_exists:
                return CandidateOutcome(
                    candidate_id=candidate_id,
                    provider_id=ref.provider_id,
                    external_id=external_id,
                    disposition=SaveDisposition.UNCHANGED,
                    store_id=str(store_id),
                )
            ref_row.last_seen_at = max(ref_row.last_seen_at, collected_at)
            self._session.add(ref_row)
            self._session.flush()
            disposition = SaveDisposition.UPDATED
        self._session.add(
            models.PlaceObservation(
                ref_id=ref_row.id,
                batch_id=batch_id,
                source=source.value,
                policy_id=policy_id,
                collected_at=collected_at,
                display_name=candidate.display_name,
                address=candidate.road_address,
                branch_name=candidate.branch_name,
                jibun_address=candidate.jibun_address,
                building_name=candidate.building_name,
                floor=candidate.floor,
                unit=candidate.unit,
                category=candidate.source_category,
                category_large=candidate.category_large,
                category_mid=candidate.category_mid,
                category_small=candidate.category_small,
                service_category=candidate.service_category,  # type: ignore[attr-defined]
                provider_stated_period=candidate.provider_stated_period,  # type: ignore[attr-defined]
                dataset_identifier=candidate.dataset_identifier,  # type: ignore[attr-defined]
                latitude=candidate.latitude,  # type: ignore[attr-defined]
                longitude=candidate.longitude,  # type: ignore[attr-defined]
            )
        )
        self._session.flush()
        return CandidateOutcome(
            candidate_id=candidate_id,
            provider_id=ref.provider_id,
            external_id=external_id,
            disposition=disposition,
            store_id=str(store_id),
        )

"""Store storage + read-path tests (P2-STORE-05 §9 / PART A.6).

Tiers, kept deliberately separable so the default run stays DB-free:

- DB-free (always): the pure decision/policy helpers and read-parameter validation.
- Live (``DATABASE_URL`` set; skipped otherwise): real ``StoreStorage.store()``
  calls - the double gate, policy precedence/scope, idempotency, candidate failure
  isolation, detail preservation, and the ``find_stores_within`` projection.
- Isolation round-trip: the ``test_db_layer`` opt-in harness executes the released
  chain (001 -> 004 -> 001 -> 004) on a UUID scratch DB.
"""

from __future__ import annotations

import os
import uuid as _uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.contracts.enums import (
    DataUseRights,
    ExecutionStatus,
    ObservationSource,
    PolicyPurpose,
)
from app.db import models
from app.db.base import Base
from app.db.engine import create_db_engine
from app.discovery.contracts import (
    ProviderPlaceRef,
    StoreCandidate,
    StoreDiscoveryResult,
)
from app.storage import (
    ERROR_PERSIST,
    SKIP_CANDIDATE_DISPLAY_ONLY,
    SKIP_CANDIDATE_UNCONFIRMED,
    SKIP_POLICY_AMBIGUOUS,
    SKIP_POLICY_DENIED,
    SKIP_POLICY_UNAVAILABLE,
    SKIP_PROVIDER,
    SKIP_PROVIDER_INACTIVE,
    SaveDisposition,
    SaveReport,
    StoreStorage,
    find_stores_within,
    get_store_view,
    plan_candidate,
    select_storage_policy,
)
from app.storage.policy import resolve_provider_purpose, resolve_provider_rights
from app.storage.service import _ApplicablePolicy

VERSIONS = Path(__file__).resolve().parents[1] / "alembic" / "versions"
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

_NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


# --- DB-free: plan + policy selection ---------------------------------------


def test_plan_new_when_no_ref_and_allowed() -> None:
    assert (
        plan_candidate(ref_store_id=None, storage_allowed=True).disposition
        == SaveDisposition.CREATED
    )


def test_plan_update_when_ref_exists() -> None:
    assert (
        plan_candidate(ref_store_id="s", storage_allowed=True).disposition
        == SaveDisposition.UPDATED
    )


def test_plan_unchanged_for_same_batch_observation() -> None:
    plan = plan_candidate(
        ref_store_id="s", storage_allowed=True, observation_exists=True
    )
    assert plan.disposition == SaveDisposition.UNCHANGED


def test_plan_blocked_without_storage_permission() -> None:
    plan = plan_candidate(ref_store_id=None, storage_allowed=False)
    assert plan.disposition == SaveDisposition.SKIPPED
    assert plan.skip_reason == "rights.unconfirmed"


def test_unknown_right_flag_is_not_upgraded_to_allowed() -> None:
    """Same as above: 미확인은 결코 허용으로 해석되지 않는다."""
    for ref in (None, "s"):
        assert (
            plan_candidate(ref_store_id=ref, storage_allowed=False).disposition
            == SaveDisposition.SKIPPED
        )


def test_provider_skip_reasons_are_stable_codes() -> None:
    assert SKIP_PROVIDER and SKIP_PROVIDER_INACTIVE


def test_report_tallies_match_outcomes() -> None:
    report = SaveReport(
        batch_id="b", outcomes=(), created=1, updated=2, unchanged=3, skipped=4
    )
    assert report.persisted == 3


def _fact(
    pid: _uuid.UUID, dataset: str | None, version: int, *, storage: bool
) -> _ApplicablePolicy:
    return _ApplicablePolicy(
        policy_id=pid,
        dataset_identifier=dataset,
        policy_version=version,
        purposes=(("STORAGE", storage),),
    )


def test_select_storage_policy_empty_is_unavailable() -> None:
    assert select_storage_policy([]) == (None, SKIP_POLICY_UNAVAILABLE)


def test_select_storage_policy_allows_single_allowed_version() -> None:
    fact = _fact(_uuid.uuid4(), None, 1, storage=True)
    assert select_storage_policy([fact]) == (fact.policy_id, None)


def test_select_storage_policy_default_denies_absent_purpose_row() -> None:
    policy = _ApplicablePolicy(
        policy_id=_uuid.uuid4(),
        dataset_identifier=None,
        policy_version=1,
        purposes=(("COLLECTION", True),),
    )
    assert select_storage_policy([policy]) == (None, SKIP_POLICY_DENIED)


def test_select_storage_policy_explicit_deny() -> None:
    fact = _fact(_uuid.uuid4(), None, 1, storage=False)
    assert select_storage_policy([fact]) == (None, SKIP_POLICY_DENIED)


def test_select_storage_policy_ambiguous_scope_or_version() -> None:
    a = _fact(_uuid.uuid4(), None, 1, storage=True)
    b = _fact(_uuid.uuid4(), "ds", 1, storage=True)
    c = _fact(_uuid.uuid4(), None, 2, storage=True)
    assert select_storage_policy([a, b]) == (None, SKIP_POLICY_AMBIGUOUS)
    assert select_storage_policy([a, c]) == (None, SKIP_POLICY_AMBIGUOUS)


def test_select_storage_policy_same_scope_and_version_multiple_rows_is_ambiguous() -> (
    None
):
    # A repeated row with the same (dataset, version) is not a stronger signal;
    # without an unambiguous single policy the conservative answer is blocked.
    a = _fact(_uuid.uuid4(), None, 1, storage=True)
    b = _fact(_uuid.uuid4(), None, 1, storage=True)
    assert select_storage_policy([a, b]) == (None, SKIP_POLICY_AMBIGUOUS)


# --- DB-free: read parameter validation -------------------------------------


def test_find_stores_within_rejects_invalid_parameters() -> None:
    for kwargs in (
        {"center_latitude": 91.0, "center_longitude": 0.0, "radius_m": 10},
        {"center_latitude": -91.0, "center_longitude": 0.0, "radius_m": 10},
        {"center_latitude": 0.0, "center_longitude": 181.0, "radius_m": 10},
        {"center_latitude": float("nan"), "center_longitude": 0.0, "radius_m": 10},
        {"center_latitude": 0.0, "center_longitude": 0.0, "radius_m": 0},
        {"center_latitude": 0.0, "center_longitude": 0.0, "radius_m": -5},
        {"center_latitude": 0.0, "center_longitude": 0.0, "radius_m": True},
        {"center_latitude": 0.0, "center_longitude": 0.0, "radius_m": 10, "limit": 0},
        {
            "center_latitude": 0.0,
            "center_longitude": 0.0,
            "radius_m": 10,
            "limit": True,
        },
    ):
        with pytest.raises((TypeError, ValueError)):
            find_stores_within(None, **kwargs)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        find_stores_within(  # type: ignore[arg-type]
            None,
            center_latitude=0.0,
            center_longitude=0.0,
            radius_m=10,
            at=datetime(2026, 1, 1),  # naive
        )


# --- Live tier (DATABASE_URL set) -------------------------------------------


def _provider_code() -> str:
    return f"test.prov.{os.urandom(4).hex()}"


def _seed(
    session: Session,
    *,
    dataset_identifier: str | None = None,
    version: int = 1,
    storage: bool = True,
    effective_from: datetime | None = None,
    effective_to: datetime | None = None,
    purposes: tuple[tuple[str, bool], ...] | None = None,
) -> tuple[models.DataSource, models.DataSourcePolicy]:
    provider = models.DataSource(
        provider_code=_provider_code(),
        name="live-test provider",
        status="ACTIVE",
        endpoint_base=None,
        contract_version="1.0.0",
    )
    session.add(provider)
    session.flush()
    policy = models.DataSourcePolicy(
        provider_id=provider.id,
        dataset_identifier=dataset_identifier,
        policy_version=version,
        basis_url="https://example.invalid/policy",
        checked_at=datetime(2026, 1, 1, tzinfo=UTC),
        effective_from=effective_from,
        effective_to=effective_to,
    )
    session.add(policy)
    session.flush()
    rows = purposes if purposes is not None else (("STORAGE", storage),)
    for purpose, allowed in rows:
        session.add(
            models.DataSourcePolicyPurpose(
                policy_id=policy.id, purpose=purpose, allowed=allowed
            )
        )
    session.flush()
    return provider, policy


def _display_policy(
    session: Session, *, effective_to: datetime | None = None
) -> tuple[models.DataSource, models.DataSourcePolicy]:
    """SERVICE_DISPLAY 전용 정책(정본 003은 정책 버전당 목적 행 1개)."""
    provider = models.DataSource(
        provider_code=_provider_code(),
        name="live-display provider",
        status="ACTIVE",
    )
    session.add(provider)
    session.flush()
    policy = models.DataSourcePolicy(
        provider_id=provider.id,
        dataset_identifier=None,
        policy_version=1,
        basis_url="https://example.invalid/display-policy",
        checked_at=datetime(2026, 1, 1, tzinfo=UTC),
        effective_to=effective_to,
    )
    session.add(policy)
    session.flush()
    session.add(
        models.DataSourcePolicyPurpose(
            policy_id=policy.id,
            purpose=PolicyPurpose.SERVICE_DISPLAY.value,
            allowed=True,
        )
    )
    session.flush()
    return provider, policy


def _manual_observation(
    session: Session,
    provider: models.DataSource,
    policy: models.DataSourcePolicy,
    *,
    external_id: str = "ext-display",
    address: str | None = "경기 성남시 분당구",
    branch_name: str | None = "서현점",
    period: str | None = "202503",
) -> tuple[models.Store, models.ProviderPlaceRef, models.PlaceObservation]:
    """표시 정책을 핀한 관측을 직접 심는다(정책 1행 제약 때문에 저장 경로를
    통과한 관측은 같은 정책에서 SERVICE_DISPLAY를 함께 가질 수 없다)."""
    store = models.Store()
    session.add(store)
    session.flush()
    ref = models.ProviderPlaceRef(
        provider_id=provider.id,
        external_id=external_id,
        store_id=store.id,
        first_seen_at=_NOW,
        last_seen_at=_NOW,
    )
    session.add(ref)
    session.flush()
    observation = models.PlaceObservation(
        ref_id=ref.id,
        batch_id="manual-display",
        source=ObservationSource.OFFICIAL_API.value,
        policy_id=policy.id,
        collected_at=_NOW,
        display_name="지점 A",
        address=address,
        branch_name=branch_name,
        latitude=37.5,
        longitude=127.1,
        provider_stated_period=period,
        dataset_identifier=None,
    )
    session.add(observation)
    session.flush()
    return store, ref, observation


def _candidate(
    display_name: str,
    external_id: str,
    *,
    data_use: DataUseRights = DataUseRights.STORE_ALLOWED,
    category: str = "카페",
    dataset: str | None = None,
    provider: str | None = None,
    latitude: float = 37.5,
    longitude: float = 127.1,
) -> StoreCandidate:
    return StoreCandidate(
        region_id="live-test",
        display_name=display_name,
        latitude=latitude,
        longitude=longitude,
        provider_refs=(
            ProviderPlaceRef(
                provider_id=provider or _provider_code(), external_id=external_id
            ),
        ),
        source_category=category,
        dataset_identifier=dataset,
        data_use=data_use,
        approx_distance_m=0,
    )


def _counts(session: Session) -> tuple[int, int, int]:
    return (
        len(session.scalars(select(models.Store)).all()),
        len(session.scalars(select(models.ProviderPlaceRef)).all()),
        len(session.scalars(select(models.PlaceObservation)).all()),
    )


@pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
def test_provider_collection_and_storage_purposes_are_resolved_separately() -> None:
    engine = create_db_engine(DATABASE_URL)
    session = Session(engine)
    try:
        provider, policy = _seed(
            session,
            purposes=(("COLLECTION", True),),
        )
        collected = resolve_provider_purpose(
            session,
            provider_code=provider.provider_code,
            dataset_identifier=None,
            purpose=PolicyPurpose.COLLECTION,
            at=_NOW,
        )
        storage = resolve_provider_purpose(
            session,
            provider_code=provider.provider_code,
            dataset_identifier=None,
            purpose=PolicyPurpose.STORAGE,
            at=_NOW,
        )
        assert collected == (policy.id, None)
        assert storage == (None, SKIP_POLICY_DENIED)
        assert (
            resolve_provider_rights(
                session,
                provider_code=provider.provider_code,
                dataset_identifier=None,
                at=_NOW,
            ).value
            == "UNKNOWN"
        )
    finally:
        session.rollback()
        session.close()
        engine.dispose()


class TestLiveStoreStorage:
    @pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
    def test_candidate_rights_gate_blocks_display_only_and_unknown(self) -> None:
        engine = create_db_engine(DATABASE_URL)
        session = Session(engine)
        try:
            provider, _ = _seed(session, storage=True)
            before = _counts(session)
            for data_use, reason in (
                (DataUseRights.DISPLAY_ONLY, SKIP_CANDIDATE_DISPLAY_ONLY),
                (DataUseRights.UNKNOWN, SKIP_CANDIDATE_UNCONFIRMED),
            ):
                report = StoreStorage(session).store(
                    StoreDiscoveryResult(
                        region_id="live-test",
                        radius_m=800,
                        status=ExecutionStatus.SUCCESS,
                        candidates=[
                            _candidate(
                                "A",
                                f"ext-{data_use.value}",
                                data_use=data_use,
                                provider=provider.provider_code,
                            )
                        ],
                    ),
                    batch_id=f"b-{data_use.value}",
                    collected_at=_NOW,
                    processed_at=_NOW,
                    commit=False,
                )
                assert report.skipped == 1
                assert report.outcomes[0].skip_reason == reason
            assert _counts(session) == before
        finally:
            session.rollback()
            session.close()
            engine.dispose()

    @pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
    def test_unregistered_and_inactive_provider_blocked(self) -> None:
        engine = create_db_engine(DATABASE_URL)
        session = Session(engine)
        try:
            store = StoreStorage(session)
            before = _counts(session)
            missing = store.store(
                StoreDiscoveryResult(
                    region_id="live-test",
                    radius_m=800,
                    status=ExecutionStatus.SUCCESS,
                    candidates=[
                        _candidate("A", "ext-missing", provider="test.no.such")
                    ],
                ),
                batch_id="b1",
                collected_at=_NOW,
                processed_at=_NOW,
                commit=False,
            )
            assert missing.outcomes[0].skip_reason == SKIP_PROVIDER
            inactive = models.DataSource(
                provider_code=_provider_code(), name="inactive", status="INACTIVE"
            )
            session.add(inactive)
            session.flush()
            report = store.store(
                StoreDiscoveryResult(
                    region_id="live-test",
                    radius_m=800,
                    status=ExecutionStatus.SUCCESS,
                    candidates=[
                        _candidate("A", "ext-inactive", provider=inactive.provider_code)
                    ],
                ),
                batch_id="b2",
                collected_at=_NOW,
                processed_at=_NOW,
                commit=False,
            )
            assert report.outcomes[0].skip_reason == SKIP_PROVIDER_INACTIVE
            assert _counts(session) == before
        finally:
            session.rollback()
            session.close()
            engine.dispose()

    @pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
    def test_policy_window_scope_and_purpose(self) -> None:
        cases = (
            (
                "expired",
                {"effective_to": datetime(2026, 11, 29, 12, tzinfo=UTC)},
                None,
                SKIP_POLICY_UNAVAILABLE,
            ),
            (
                "future-effective",
                {"effective_from": datetime(2026, 12, 1, 12, tzinfo=UTC)},
                None,
                SKIP_POLICY_UNAVAILABLE,
            ),
            (
                "dataset-scope-mismatch",
                {"dataset_identifier": "dsB"},
                "dsA",
                SKIP_POLICY_UNAVAILABLE,
            ),
            (
                "purpose-row-absent",
                {"purposes": (("COLLECTION", True),)},
                None,
                SKIP_POLICY_DENIED,
            ),
        )
        for label, policy_kwargs, candidate_dataset, expected in cases:
            engine = create_db_engine(DATABASE_URL)
            session = Session(engine)
            try:
                provider, _ = _seed(session, **policy_kwargs)
                before = _counts(session)
                report = StoreStorage(session).store(
                    StoreDiscoveryResult(
                        region_id="live-test",
                        radius_m=800,
                        status=ExecutionStatus.SUCCESS,
                        candidates=[
                            _candidate(
                                "A",
                                f"ext-{label}",
                                dataset=candidate_dataset,
                                provider=provider.provider_code,
                            )
                        ],
                    ),
                    batch_id=f"b-{label}",
                    collected_at=_NOW,
                    processed_at=_NOW,
                    commit=False,
                )
                assert report.skipped == 1, label
                assert report.outcomes[0].skip_reason == expected, label
                assert _counts(session) == before, label
            finally:
                session.rollback()
                session.close()
                engine.dispose()

    @pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
    def test_overlapping_versions_are_ambiguous(self) -> None:
        engine = create_db_engine(DATABASE_URL)
        session = Session(engine)
        try:
            provider, _ = _seed(session, storage=True)
            before = _counts(session)
            v2 = models.DataSourcePolicy(
                provider_id=provider.id,
                dataset_identifier=None,
                policy_version=2,
                basis_url="https://example.invalid/policy-v2",
                checked_at=datetime(2026, 1, 1, tzinfo=UTC),
            )
            session.add(v2)
            session.flush()
            session.add(
                models.DataSourcePolicyPurpose(
                    policy_id=v2.id, purpose=PolicyPurpose.STORAGE.value, allowed=True
                )
            )
            session.flush()
            report = StoreStorage(session).store(
                StoreDiscoveryResult(
                    region_id="live-test",
                    radius_m=800,
                    status=ExecutionStatus.SUCCESS,
                    candidates=[
                        _candidate("A", "ext-ambig", provider=provider.provider_code)
                    ],
                ),
                batch_id="b-ambig",
                collected_at=_NOW,
                processed_at=_NOW,
                commit=False,
            )
            assert report.outcomes[0].skip_reason == SKIP_POLICY_AMBIGUOUS
            assert _counts(session) == before
        finally:
            session.rollback()
            session.close()
            engine.dispose()

    @pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
    def test_latest_denied_policy_has_no_past_fallback(self) -> None:
        engine = create_db_engine(DATABASE_URL)
        session = Session(engine)
        try:
            provider, _ = _seed(
                session,
                storage=True,
                effective_to=datetime(2026, 11, 1, tzinfo=UTC),
            )
            v2 = models.DataSourcePolicy(
                provider_id=provider.id,
                dataset_identifier=None,
                policy_version=2,
                basis_url="https://example.invalid/policy-v2",
                checked_at=datetime(2026, 1, 1, tzinfo=UTC),
                effective_from=datetime(2026, 11, 2, tzinfo=UTC),
            )
            session.add(v2)
            session.flush()
            session.add(
                models.DataSourcePolicyPurpose(
                    policy_id=v2.id, purpose=PolicyPurpose.STORAGE.value, allowed=False
                )
            )
            session.flush()
            before = _counts(session)
            report = StoreStorage(session).store(
                StoreDiscoveryResult(
                    region_id="live-test",
                    radius_m=800,
                    status=ExecutionStatus.SUCCESS,
                    candidates=[
                        _candidate("A", "ext-latest", provider=provider.provider_code)
                    ],
                ),
                batch_id="b-latest",
                collected_at=_NOW,
                processed_at=_NOW,
                commit=False,
            )
            assert report.skipped == 1
            # 만료된 구버전이 아니라 현재 적용 버전의 금지가 근거.
            assert report.outcomes[0].skip_reason == SKIP_POLICY_DENIED
            assert _counts(session) == before
        finally:
            session.rollback()
            session.close()
            engine.dispose()

    @pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
    def test_same_batch_idempotent_and_new_batch_new_observation(self) -> None:
        engine = create_db_engine(DATABASE_URL)
        session = Session(engine)
        try:
            provider, _ = _seed(session, storage=True)

            def make_result() -> StoreDiscoveryResult:
                return StoreDiscoveryResult(
                    region_id="live-test",
                    radius_m=800,
                    status=ExecutionStatus.SUCCESS,
                    candidates=[
                        _candidate("A", "ext-1", provider=provider.provider_code)
                    ],
                )

            store = StoreStorage(session)
            before = _counts(session)
            first = store.store(
                make_result(),
                batch_id="b1",
                collected_at=_NOW,
                processed_at=_NOW,
                commit=False,
            )
            second = store.store(
                make_result(),
                batch_id="b1",
                collected_at=_NOW,
                processed_at=_NOW,
                commit=False,
            )
            third = store.store(
                make_result(),
                batch_id="b2",
                collected_at=_NOW,
                processed_at=_NOW,
                commit=False,
            )
            assert (first.created, first.unchanged, first.updated) == (1, 0, 0)
            assert (second.created, second.unchanged, second.updated) == (0, 1, 0)
            assert (third.created, third.unchanged, third.updated) == (0, 0, 1)
            assert tuple(a - b for a, b in zip(_counts(session), before)) == (1, 1, 2)
        finally:
            session.rollback()
            session.close()
            engine.dispose()

    @pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
    def test_same_name_different_external_ids_not_merged(self) -> None:
        engine = create_db_engine(DATABASE_URL)
        session = Session(engine)
        try:
            provider, _ = _seed(session, storage=True)
            before = _counts(session)
            report = StoreStorage(session).store(
                StoreDiscoveryResult(
                    region_id="live-test",
                    radius_m=800,
                    status=ExecutionStatus.SUCCESS,
                    candidates=[
                        _candidate(
                            "같은 이름", "ext-a", provider=provider.provider_code
                        ),
                        _candidate(
                            "같은 이름", "ext-b", provider=provider.provider_code
                        ),
                    ],
                ),
                batch_id="b",
                collected_at=_NOW,
                processed_at=_NOW,
                commit=False,
            )
            assert report.created == 2
            assert tuple(
                count - base for count, base in zip(_counts(session), before)
            ) == (
                2,
                2,
                2,
            )
        finally:
            session.rollback()
            session.close()
            engine.dispose()

    @pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
    def test_candidate_failure_isolated_no_orphans(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        engine = create_db_engine(DATABASE_URL)
        session = Session(engine)
        try:
            provider, _ = _seed(session, storage=True)
            before = _counts(session)
            original = StoreStorage._store_candidate

            def flaky(
                self: StoreStorage,
                candidate: StoreCandidate,
                ref: ProviderPlaceRef,
                **kw: object,
            ):
                if ref.external_id == "ext-boom":
                    raise RuntimeError("synthetic candidate failure")
                return original(self, candidate, ref, **kw)  # type: ignore[arg-type]

            monkeypatch.setattr(StoreStorage, "_store_candidate", flaky)
            report = StoreStorage(session).store(
                StoreDiscoveryResult(
                    region_id="live-test",
                    radius_m=800,
                    status=ExecutionStatus.SUCCESS,
                    candidates=[
                        _candidate("good", "ext-ok", provider=provider.provider_code),
                        _candidate("boom", "ext-boom", provider=provider.provider_code),
                    ],
                ),
                batch_id="b-iso",
                collected_at=_NOW,
                processed_at=_NOW,
                commit=False,
            )
            assert report.created == 1
            assert report.skipped == 1
            assert report.outcomes[1].error_code == ERROR_PERSIST
            assert tuple(
                count - base for count, base in zip(_counts(session), before)
            ) == (
                1,
                1,
                1,
            )
        finally:
            session.rollback()
            session.close()
            engine.dispose()

    @pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
    def test_detail_fields_roundtrip_and_read_projection(self) -> None:
        engine = create_db_engine(DATABASE_URL)
        session = Session(engine)
        try:
            provider, _ = _seed(session, storage=True)
            candidate = StoreCandidate(
                region_id="live-test",
                display_name="지점 A",
                latitude=37.5,
                longitude=127.1,
                provider_refs=(
                    ProviderPlaceRef(
                        provider_id=provider.provider_code, external_id="ext-detail"
                    ),
                ),
                source_category="카페",
                dataset_identifier="15012005",
                branch_name="서현점",
                road_address="경기 성남시 분당구",
                jibun_address="123-4",
                category_large="I2",
                category_mid="I201",
                category_small="I20102",
                building_name="테스트빌딩",
                floor="1",
                unit="101",
                provider_stated_period="202503",
                data_use=DataUseRights.STORE_ALLOWED,
                approx_distance_m=0,
            )
            report = StoreStorage(session).store(
                StoreDiscoveryResult(
                    region_id="live-test",
                    radius_m=800,
                    status=ExecutionStatus.SUCCESS,
                    candidates=[candidate],
                ),
                batch_id="b-detail",
                collected_at=_NOW,
                processed_at=_NOW,
                commit=False,
            )
            assert report.created == 1
            observation = session.scalars(
                select(models.PlaceObservation)
                .join(
                    models.ProviderPlaceRef,
                    models.PlaceObservation.ref_id == models.ProviderPlaceRef.id,
                )
                .where(models.ProviderPlaceRef.external_id == "ext-detail")
            ).one()
            assert observation.branch_name == "서현점"
            assert observation.address == "경기 성남시 분당구"
            assert observation.jibun_address == "123-4"
            assert observation.category_large == "I2"
            assert observation.category_mid == "I201"
            assert observation.category_small == "I20102"
            assert observation.building_name == "테스트빌딩"
            assert observation.floor == "1"
            assert observation.unit == "101"
            assert observation.provider_stated_period == "202503"
            assert observation.dataset_identifier == "15012005"
            # 저장 게이트는 STORAGE 목적만 판정했다: 같은 정책에 SERVICE_DISPLAY가
            # 없으면 조회 투영에서 보이지 않는다(저장과 표시는 별개 판정).
            assert (
                find_stores_within(
                    session,
                    center_latitude=37.5,
                    center_longitude=127.1,
                    radius_m=1.0,
                    at=_NOW,
                )
                == []
            )
            # 표시 권한이 확인된 관측은 투영된다(현행 003 물리: 정책 버전당 목적 행 1).
            display_provider, display_policy = _display_policy(session)
            _manual_observation(
                session,
                display_provider,
                display_policy,
                address="경기 성남시 분당구",
                branch_name="서현점",
                period="202503",
            )
            views = find_stores_within(
                session,
                center_latitude=37.5,
                center_longitude=127.1,
                radius_m=1.0,
                at=_NOW,
            )
            assert len(views) == 1
            view = views[0]
            assert view.store_id is not None
            assert view.policy_id is not None
            assert view.address == "경기 성남시 분당구"
            assert view.branch_name == "서현점"
            assert view.distance_m is not None and view.distance_m < 1.0
        finally:
            session.rollback()
            session.close()
            engine.dispose()

    @pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
    def test_read_respects_policy_expiry(self) -> None:
        engine = create_db_engine(DATABASE_URL)
        session = Session(engine)
        try:
            provider, policy = _display_policy(session)
            _manual_observation(session, provider, policy)
            assert (
                len(
                    find_stores_within(
                        session,
                        center_latitude=37.5,
                        center_longitude=127.1,
                        radius_m=1.0,
                        at=_NOW,
                    )
                )
                == 1
            )
            # 정책 유효기간 종료 → 조회 노출 제한(관측 행 자체는 보존).
            policy.effective_to = datetime(2026, 11, 29, tzinfo=UTC)
            session.flush()
            assert (
                find_stores_within(
                    session,
                    center_latitude=37.5,
                    center_longitude=127.1,
                    radius_m=1.0,
                    at=_NOW,
                )
                == []
            )
        finally:
            session.rollback()
            session.close()
            engine.dispose()

    @pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
    def test_read_gate_allows_multi_purpose_single_version(self) -> None:
        # A.1/A.2: 한 버전에 STORAGE·SERVICE_DISPLAY 동시 결정 + 조회 게이트가
        # 공통 판정(목적만 다름)을 쓴다.
        engine = create_db_engine(DATABASE_URL)
        session = Session(engine)
        try:
            provider, _ = _seed(
                session,
                purposes=(("STORAGE", True), ("SERVICE_DISPLAY", True)),
            )
            StoreStorage(session).store(
                StoreDiscoveryResult(
                    region_id="live-test",
                    radius_m=800,
                    status=ExecutionStatus.SUCCESS,
                    candidates=[
                        _candidate(
                            "multi", "ext-multi", provider=provider.provider_code
                        )
                    ],
                ),
                batch_id="b-multi",
                collected_at=_NOW,
                processed_at=_NOW,
                commit=False,
            )
            views = find_stores_within(
                session,
                center_latitude=37.5,
                center_longitude=127.1,
                radius_m=1.0,
                at=_NOW,
            )
            assert [v.display_name for v in views] == ["multi"]
            assert get_store_view(session, views[0].store_id, at=_NOW) is not None
        finally:
            session.rollback()
            session.close()
            engine.dispose()

    @pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
    def test_read_gate_storage_only_blocks_display(self) -> None:
        engine = create_db_engine(DATABASE_URL)
        session = Session(engine)
        try:
            provider, _ = _seed(
                session,
                purposes=(("STORAGE", True), ("SERVICE_DISPLAY", False)),
            )
            report = StoreStorage(session).store(
                StoreDiscoveryResult(
                    region_id="live-test",
                    radius_m=800,
                    status=ExecutionStatus.SUCCESS,
                    candidates=[
                        _candidate("s-only", "ext-s", provider=provider.provider_code)
                    ],
                ),
                batch_id="b-sonly",
                collected_at=_NOW,
                processed_at=_NOW,
                commit=False,
            )
            assert report.persisted == 1  # 저장 게이트 통과
            assert (
                find_stores_within(
                    session,
                    center_latitude=37.5,
                    center_longitude=127.1,
                    radius_m=1.0,
                    at=_NOW,
                )
                == []
            )  # 표시 게이트는 별개 판정
        finally:
            session.rollback()
            session.close()
            engine.dispose()

    @pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
    def test_read_blocks_when_current_version_denies(self) -> None:
        # A.2: 과거 관측 + 과거 허용 버전이 있어도 조회 시점 적용 버전이
        # 금지면 그 관측은 노출되지 않는다(과거 버전 회귀 금지).
        engine = create_db_engine(DATABASE_URL)
        session = Session(engine)
        try:
            provider, policy = _seed(
                session,
                purposes=(("STORAGE", True), ("SERVICE_DISPLAY", True)),
            )
            policy.effective_to = datetime(
                2026, 12, 1, tzinfo=UTC
            )  # v1은 조회 시점에 만료
            policy2 = models.DataSourcePolicy(
                provider_id=provider.id,
                dataset_identifier=None,
                policy_version=2,
                basis_url="https://example.invalid/policy-v2",
                checked_at=_NOW,
                effective_from=datetime(2026, 12, 1, tzinfo=UTC),
            )
            session.add(policy2)
            session.flush()
            session.add(
                models.DataSourcePolicyPurpose(
                    policy_id=policy2.id,
                    purpose=PolicyPurpose.SERVICE_DISPLAY.value,
                    allowed=False,
                )
            )
            StoreStorage(session).store(
                StoreDiscoveryResult(
                    region_id="live-test",
                    radius_m=800,
                    status=ExecutionStatus.SUCCESS,
                    candidates=[
                        _candidate("v2", "ext-v2", provider=provider.provider_code)
                    ],
                ),
                batch_id="b-v2",
                collected_at=_NOW,
                processed_at=_NOW,
                commit=False,
            )
            blocked = find_stores_within(
                session,
                center_latitude=37.5,
                center_longitude=127.1,
                radius_m=1.0,
                at=datetime(2026, 12, 2, 12, 0, tzinfo=UTC),
            )
            assert blocked == []
        finally:
            session.rollback()
            session.close()
            engine.dispose()

    @pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
    def test_read_blocks_inactive_provider(self) -> None:
        engine = create_db_engine(DATABASE_URL)
        session = Session(engine)
        try:
            provider = models.DataSource(
                provider_code=_provider_code(), name="inactive", status="INACTIVE"
            )
            session.add(provider)
            session.flush()
            policy = models.DataSourcePolicy(
                provider_id=provider.id,
                dataset_identifier=None,
                policy_version=1,
                basis_url="https://example.invalid/display-policy",
                checked_at=_NOW,
            )
            session.add(policy)
            session.flush()
            session.add(
                models.DataSourcePolicyPurpose(
                    policy_id=policy.id,
                    purpose=PolicyPurpose.SERVICE_DISPLAY.value,
                    allowed=True,
                )
            )
            _manual_observation(session, provider, policy)
            assert (
                find_stores_within(
                    session,
                    center_latitude=37.5,
                    center_longitude=127.1,
                    radius_m=1000.0,
                    at=_NOW,
                )
                == []
            )
        finally:
            session.rollback()
            session.close()
            engine.dispose()

    @pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
    def test_same_collected_at_is_selected_deterministically(self) -> None:
        engine = create_db_engine(DATABASE_URL)
        session = Session(engine)
        try:
            provider, policy = _display_policy(session)
            store, ref, _observation = _manual_observation(session, provider, policy)
            session.add_all(
                [
                    models.PlaceObservation(
                        ref_id=ref.id,
                        batch_id="b-dup-1",
                        source=ObservationSource.OFFICIAL_API.value,
                        policy_id=policy.id,
                        collected_at=_NOW,
                        display_name="지점 B",
                    ),
                    models.PlaceObservation(
                        ref_id=ref.id,
                        batch_id="b-dup-2",
                        source=ObservationSource.OFFICIAL_API.value,
                        policy_id=policy.id,
                        collected_at=_NOW,
                        display_name="지점 C",
                    ),
                ]
            )
            session.flush()
            rows = list(
                session.scalars(
                    select(models.PlaceObservation).where(
                        models.PlaceObservation.ref_id == ref.id,
                        models.PlaceObservation.collected_at == _NOW,
                    )
                )
            )
            expected = max(
                rows, key=lambda obs: (obs.collected_at, obs.batch_id, obs.id)
            ).display_name
            first = get_store_view(session, store.id, at=_NOW)
            second = get_store_view(session, store.id, at=_NOW)
            assert first is not None and second is not None
            assert first.display_name == second.display_name == expected
        finally:
            session.rollback()
            session.close()
            engine.dispose()

    @pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
    def test_category_filter_applies_before_limit(self) -> None:
        # A.3: 업종 필터·중복 제거가 결과 개수 제한보다 먼저.
        engine = create_db_engine(DATABASE_URL)
        session = Session(engine)
        try:
            provider, _ = _seed(
                session,
                purposes=(("STORAGE", True), ("SERVICE_DISPLAY", True)),
            )
            offsets = (
                ("ext-cafe-1", "카페", 100),
                ("ext-bunsik-1", "분식", 200),
                ("ext-cafe-2", "카페", 300),
                ("ext-bakery-1", "베이커리", 400),
            )
            candidates = [
                _candidate(
                    f"{category} {ext}",
                    ext,
                    provider=provider.provider_code,
                    category=category,
                    latitude=37.5 + meters / 111195.0,
                )
                for ext, category, meters in offsets
            ]
            StoreStorage(session).store(
                StoreDiscoveryResult(
                    region_id="live-test",
                    radius_m=800,
                    status=ExecutionStatus.SUCCESS,
                    candidates=candidates,
                ),
                batch_id="cat-filter",
                collected_at=_NOW,
                processed_at=_NOW,
                commit=False,
            )
            bakery = find_stores_within(
                session,
                center_latitude=37.5,
                center_longitude=127.1,
                radius_m=1000.0,
                at=_NOW,
                category="베이커리",
                limit=1,
            )
            assert [v.category for v in bakery] == ["베이커리"]
            nearest = find_stores_within(
                session,
                center_latitude=37.5,
                center_longitude=127.1,
                radius_m=1000.0,
                at=_NOW,
                limit=1,
            )
            assert [v.category for v in nearest] == ["카페"]
        finally:
            session.rollback()
            session.close()
            engine.dispose()

    @pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
    def test_purpose_rows_reject_duplicate_within_version(self) -> None:
        engine = create_db_engine(DATABASE_URL)
        session = Session(engine)
        try:
            _, policy = _seed(session)
            session.add(
                models.DataSourcePolicyPurpose(
                    policy_id=policy.id,
                    purpose=PolicyPurpose.SERVICE_DISPLAY.value,
                    allowed=True,
                )
            )
            session.flush()
            rejected = True
            try:
                session.add(
                    models.DataSourcePolicyPurpose(
                        policy_id=policy.id,
                        purpose=PolicyPurpose.SERVICE_DISPLAY.value,
                        allowed=False,
                    )
                )
                session.flush()
            except IntegrityError:
                rejected = False
            assert rejected is False
        finally:
            session.rollback()
            session.close()
            engine.dispose()


class TestStructuralConstraints:
    def _table(self, name: str) -> sa.Table:
        return Base.metadata.tables[name]

    def test_expected_tables_registered(self) -> None:
        assert {
            "data_providers",
            "data_usage_policies",
            "data_usage_policy_purposes",
            "provider_place_refs",
            "place_observations",
        } <= set(Base.metadata.tables)

    def test_primary_keys_are_uuid(self) -> None:
        from sqlalchemy.dialects.postgresql import UUID as PGUUID

        for name in (
            "data_providers",
            "data_usage_policies",
            "data_usage_policy_purposes",
            "provider_place_refs",
            "place_observations",
        ):
            pk_columns = [
                column for column in self._table(name).columns if column.primary_key
            ]
            assert pk_columns, name
            if name == "data_usage_policy_purposes":
                # 복합 키: id(uuid) + purpose(text)
                assert isinstance(pk_columns[0].type, PGUUID)
                assert not isinstance(pk_columns[1].type, PGUUID)
            else:
                assert all(isinstance(column.type, PGUUID) for column in pk_columns), (
                    name
                )

    def test_policy_purpose_composite_primary_key(self) -> None:
        # A.1: 정책 버전당 목적 1개(PK=policy_id) → (policy_id, purpose). 중복
        # 방지는 복합 PK가 담당하며 별도 단위 제약을 두지 않는다.
        table = self._table("data_usage_policy_purposes")
        assert {column.name for column in table.primary_key.columns} == {
            "policy_id",
            "purpose",
        }
        uniques = {
            tuple(column.name for column in constraint.columns)
            for constraint in table.constraints
            if isinstance(constraint, sa.UniqueConstraint)
        }
        assert ("policy_id", "purpose") not in uniques

    def test_provider_ref_unique_provider_external(self) -> None:
        unique = {
            tuple(column.name for column in constraint.columns)
            for constraint in self._table("provider_place_refs").constraints
            if isinstance(constraint, sa.UniqueConstraint)
        }
        assert ("provider_id", "external_id") in unique

    def test_observation_idempotency_key(self) -> None:
        unique = {
            tuple(column.name for column in constraint.columns)
            for constraint in self._table("place_observations").constraints
            if isinstance(constraint, sa.UniqueConstraint)
        }
        assert ("batch_id", "ref_id") in unique

    def test_foreign_keys_restrict(self) -> None:
        for table_name, expected in (
            ("data_usage_policies", "data_providers.id"),
            ("data_usage_policy_purposes", "data_usage_policies.id"),
            ("provider_place_refs", "data_providers.id"),
            ("provider_place_refs", "stores.id"),
            ("place_observations", "provider_place_refs.id"),
            ("place_observations", "data_usage_policies.id"),
        ):
            actions = {
                (element.target_fullname, constraint.ondelete)
                for constraint in self._table(table_name).foreign_key_constraints
                for element in constraint.elements
            }
            assert (expected, "RESTRICT") in actions, (table_name, expected)

    def test_policy_purpose_allowed_column(self) -> None:
        column = self._table("data_usage_policy_purposes").c.allowed
        assert str(column.type) == "BOOLEAN"

    def test_time_columns_are_tz_aware(self) -> None:
        for name in (
            "data_providers",
            "data_usage_policies",
            "provider_place_refs",
            "place_observations",
        ):
            for column in self._table(name).columns:
                if isinstance(column.type, sa.DateTime):
                    assert column.type.timezone is True, (name, column.name)

    def test_observation_detail_columns_registered(self) -> None:
        columns = set(self._table("place_observations").columns.keys())
        expected = {
            "branch_name",
            "jibun_address",
            "building_name",
            "floor",
            "unit",
            "category_large",
            "category_mid",
            "category_small",
            "service_category",
            "provider_stated_period",
            "dataset_identifier",
        }
        assert expected <= columns

    def test_migration_head_is_004_and_parented_to_003(self) -> None:
        import importlib.util

        def load(name: str, path: Path) -> object:
            spec = importlib.util.spec_from_file_location(f"_p2store05_{name}", path)
            assert spec and spec.loader
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module

        revisions = {
            module.revision: module.down_revision
            for module in (
                load("001", VERSIONS / "001_p1db02_migration_probe.py"),
                load("002", VERSIONS / "002_p1data01_domain_tables.py"),
                load("003", VERSIONS / "003_p2store05_provider_storage.py"),
                load("004", VERSIONS / "004_p2store05_observation_detail.py"),
            )
        }
        assert revisions == {
            "001": None,
            "002": "001",
            "003": "002",
            "004": "003",
        }

"""반복 실행 가능한 매장 수집 배치 러너 (LONG-RUN-01 PART D.1/D.2).

실행 구조::

    StoreDiscoveryInput
      → ① 공급자·권한 확인 (registered provider + 후보 권리·정책 게이트)
      → ② SemasPlaceProvider (호출 예산 관리기를 통한 실제 호출)
      → ③ StoreDiscovery (검색·검증·페이지네이션)
      → ④ StoreStorage (권리 게이트 저장; 저장 플래그 필요)
      → ⑤ 실행 결과 보고

- CLI/기본 안전 모드: 기본은 **dry-run**이며 외부 API 호출·실데이터 저장이 없다.
  실제 호출·저장은 명시 플래그일 때만. **자동 스케줄·웹 요청 트리거 금지**
  (로컬/배치 진입점이며 사용자 요청 처리 경로가 아니다).
- 각 경계에서 구조화 결과 분리·보고; 예외 시 비밀정보·실원본 비기록.
- 부분 성공 vs 완전 실패 구분은 StoreDiscovery 상태·이슈 + 단계별 결과로 보고.
- 호출 예산: 어댑터와 동일한 예산 인스턴스를 전달하는 구성이 가능하며
  (어댑터가 시도별 예약·회계), 예산 없는 실호출은 어댑터 규칙상 거부된다.
- 저장은 ④의 권리 게이트(후보·공급자·정책) 통과 시에만.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from app.contracts.enums import (
    DataUseRights,
    ExecutionStatus,
    ObservationSource,
    PolicyPurpose,
)
from app.discovery.contracts import (
    StoreDiscoveryInput,
    StoreDiscoveryResult,
)
from app.discovery.providers import PlaceSearchProvider

__all__ = ["Pipeline", "PipelineReport", "StageOutcome", "build_arg_parser", "main"]

NO_CALLS = "no.external.calls"
NO_STORE = "no.storage.write"

# Official category codes -> product-facing labels. Source values remain in
# ``category_large`` / ``category_mid`` / ``category_small``; this mapping is
# presentation only and is never used to invent a provider category.
SEMAS_CATEGORY_MAPPING: Mapping[str, str] = {
    "I2": "음식점",
    "I21201": "카페",
    "I20501": "베이커리",
}


@dataclass(frozen=True, slots=True)
class StageOutcome:
    """단계 1개의 결과(구조화·비밀정보 없음)."""

    stage: str
    status: str
    counts: dict[str, int] = field(default_factory=dict)
    error_code: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def _status_for_result(result: StoreDiscoveryResult) -> str:
    """Map engine status onto a stage outcome without upgrading failures."""
    if result.status is ExecutionStatus.SUCCESS:
        return "ok"
    if result.status is ExecutionStatus.RESTRICTED:
        return "blocked"
    if result.status is ExecutionStatus.PARTIAL:
        return "partial"
    if result.status is ExecutionStatus.FAILED:
        return "error"
    return "partial"


@dataclass(frozen=True, slots=True)
class PipelineReport:
    """배치 실행 결과 보고(비밀정보·원본 미포함)."""

    batch_id: str
    stages: tuple[StageOutcome, ...]
    dry_run: bool
    real_calls: bool
    store_enabled: bool

    @property
    def failed(self) -> bool:
        return any(outcome.status == "error" for outcome in self.stages)

    @property
    def partial(self) -> bool:
        return any(outcome.status == "partial" for outcome in self.stages)

    @property
    def blocked(self) -> bool:
        return any(outcome.status == "blocked" for outcome in self.stages)

    @property
    def exit_code(self) -> int:
        """CLI 종료 코드: 부분 성공(2)은 완전 실패(1)와 구분한다.

        ``failed``는 검색/저장 예외처럼 전체 실행을 실패시킨 경우, ``blocked``
        는 전부 권리 차단, ``partial``은 일부 저장·일부 차단 또는 공급자
        일부 실패를 뜻한다. 부분 성공은 "실패"와 같지만 동일한 exit code로
        둘러 표현하지 않고 2로 되돌려 상위 자동화가 재시도와 완전 실패를
        구분할 수 있게 한다. 0은 전부 정상 완료다.
        """
        if self.failed or self.blocked:
            return 1
        if self.partial:
            return 2
        return 0


class StoreSink(Protocol):
    """저장 경계 프로토콜(StoreStorage.store 시그니처 그대로)."""

    def store(
        self,
        result: StoreDiscoveryResult,
        *,
        batch_id: str,
        collected_at: datetime,
        source: ObservationSource = ObservationSource.OFFICIAL_API,
        commit: bool = True,
    ) -> Any: ...


class Pipeline:
    """단계 파이프라인 — 경계 실패는 단계 결과로 분리·보고된다."""

    def __init__(
        self,
        *,
        providers: dict[str, PlaceSearchProvider],
        store_sink: StoreSink | None = None,
        page_budget: int | None = None,
    ) -> None:
        self._providers = dict(providers)
        self._store_sink = store_sink
        self._page_budget = page_budget

    def run(
        self,
        discovery: StoreDiscoveryInput,
        *,
        batch_id: str,
        collected_at: datetime,
        dry_run: bool | None = None,
        real_calls: bool = False,
        store: bool = False,
        budget: object | None = None,
        source: ObservationSource = ObservationSource.OFFICIAL_API,
    ) -> PipelineReport:
        if not batch_id.strip():
            raise ValueError("batch_id must not be blank")
        if collected_at.tzinfo is None or collected_at.utcoffset() is None:
            raise ValueError("collected_at must be timezone-aware")
        if dry_run is None:
            dry_run = not (real_calls or store)
        if dry_run and (real_calls or store):
            raise ValueError("dry-run cannot combine with real_calls/store")
        stages: list[StageOutcome] = [self._input_stage(discovery)]
        if dry_run:
            stages.append(StageOutcome("1.providers", "skipped", {"reason": NO_CALLS}))
            stages.append(StageOutcome("2.search", "skipped", {"reason": NO_CALLS}))
            stages.append(StageOutcome("3.store", "skipped", {"reason": NO_STORE}))
            stages.append(StageOutcome("4.report", "ok", {"mode": "dry-run"}))
            return PipelineReport(
                batch_id=batch_id,
                stages=tuple(stages),
                dry_run=True,
                real_calls=False,
                store_enabled=False,
            )
        if real_calls and not budget:
            # 예산 없는 실호출 금지 — 호출 0으로 거부(어댑터 규칙과 동일 원칙).
            stages.append(
                StageOutcome(
                    "1.providers",
                    "error",
                    {"reason": NO_CALLS},
                    "budget.not_configured",
                )
            )
            stages.append(StageOutcome("2.search", "skipped", {"reason": NO_CALLS}))
            stages.append(StageOutcome("3.store", "skipped", {"reason": NO_CALLS}))
            stages.append(
                StageOutcome("4.report", "ok", {"mode": "real-calls-blocked"})
            )
            return PipelineReport(
                batch_id=batch_id,
                stages=tuple(stages),
                dry_run=False,
                real_calls=True,
                store_enabled=store,
            )
        # 실모드 — ① 등록 공급자 확인(실패 시 이후 단계 분리·보고).
        registry = self._registry_stage(discovery.allowed_provider_ids)
        stages.append(registry)
        if registry.status != "ok":
            stages.append(StageOutcome("2.search", "skipped", {"reason": "registry"}))
            stages.append(StageOutcome("3.store", "skipped", {"reason": "registry"}))
            stages.append(StageOutcome("4.report", "ok", {"mode": "aborted"}))
            return PipelineReport(
                batch_id=batch_id,
                stages=tuple(stages),
                dry_run=False,
                real_calls=True,
                store_enabled=store,
            )
        search_outcome, result = self._search_stage(discovery)
        stages.append(search_outcome)
        if store:
            stages.append(
                self._store_stage(
                    result, batch_id=batch_id, collected_at=collected_at, source=source
                )
            )
        else:
            stages.append(StageOutcome("3.store", "skipped", {"reason": NO_STORE}))
        stages.append(StageOutcome("4.report", "ok", {"status": result.status.value}))
        return PipelineReport(
            batch_id=batch_id,
            stages=tuple(stages),
            dry_run=False,
            real_calls=True,
            store_enabled=store,
        )

    # -- 단계 ------------------------------------------------------------------

    @staticmethod
    def _input_stage(discovery: StoreDiscoveryInput) -> StageOutcome:
        # 입력 검증은 Pydantic 통과분이므로 여기서는 메타데이터만 집계.
        return StageOutcome(
            "0.input",
            "ok",
            {
                "radius_m": discovery.radius_m,
                "categories": len(discovery.categories),
                "providers": len(discovery.allowed_provider_ids),
            },
        )

    def _registry_stage(self, provider_ids: Sequence[str]) -> StageOutcome:
        """① 등록 공급자 확인(상태·권한 세부는 검색/저장 게이트와 연계)."""
        missing = sorted(pid for pid in provider_ids if pid not in self._providers)
        if missing:
            return StageOutcome(
                "1.providers",
                "error",
                {"missing": len(missing)},
                "registry.provider_missing",
            )
        return StageOutcome("1.providers", "ok", {"providers": len(provider_ids)})

    def _search_stage(
        self, discovery: StoreDiscoveryInput
    ) -> tuple[StageOutcome, StoreDiscoveryResult]:
        from app.discovery.coordinator import StoreDiscovery

        engine = StoreDiscovery(self._providers, page_budget=self._page_budget)
        try:
            result = engine.execute(discovery)
        except Exception:  # noqa: BLE001 - 단계 분리·코드만 기록
            return (
                StageOutcome("2.search", "error", {}, "search.error"),
                StoreDiscoveryResult(
                    region_id=discovery.region_id,
                    radius_m=discovery.radius_m,
                    status=ExecutionStatus.FAILED,
                ),
            )
        return (
            StageOutcome(
                "2.search",
                _status_for_result(result),
                {
                    "candidates": len(result.candidates),
                    "issues": len(result.issues),
                    "status": result.status.value,
                },
            ),
            result,
        )

    def _store_stage(
        self,
        result: StoreDiscoveryResult,
        *,
        batch_id: str,
        collected_at: datetime,
        source: ObservationSource,
    ) -> StageOutcome:
        try:
            report = self._store_sink.store(
                result,
                batch_id=batch_id,
                collected_at=collected_at,
                source=source,
            )
        except Exception:  # noqa: BLE001 - 코드만 기록
            return StageOutcome("3.store", "error", {}, "store.failed")
        persisted = int(getattr(report, "persisted", 0))
        skipped = int(getattr(report, "skipped", 0))
        counts = {
            "created": int(getattr(report, "created", 0)),
            "updated": int(getattr(report, "updated", 0)),
            "unchanged": int(getattr(report, "unchanged", 0)),
            "skipped": skipped,
        }
        if persisted == 0 and skipped:
            return StageOutcome("3.store", "blocked", counts, "store.blocked")
        if skipped:
            return StageOutcome("3.store", "partial", counts, "store.partially_blocked")
        return StageOutcome("3.store", "ok", counts)


def _build_provider_registry(
    provider_ids: Sequence[str],
    *,
    budget: object | None = None,
    rights: Mapping[str, DataUseRights] | None = None,
) -> dict[str, PlaceSearchProvider]:
    """요청된 공급자만 명시적으로 등록한다(조용한 대체 없음).

    알 수 없는 공급자 id는 여기서 대체하지 않고 ``1.providers`` 단계가
    ``registry.provider_missing``으로 보고한다. ``semas``의 ``data_use``는
    고정 ``STORE_ALLOWED``가 아니며, 호출자가 등록된 정책에서 계산한 값만
    사용한다. 값을 계산하지 못한 경우 공급자는 기본 ``UNKNOWN``을 유지하고
    검색 전에 엔진의 권리 게이트에서 차단된다.
    """
    registry: dict[str, PlaceSearchProvider] = {}
    granted = dict(rights or {})
    for provider_id in provider_ids:
        if provider_id == "synthetic":
            from app.discovery.providers import SyntheticPlaceProvider

            registry[provider_id] = SyntheticPlaceProvider()
        elif provider_id == "semas":
            from app.discovery.semas_provider import SemasPlaceProvider

            kwargs: dict[str, Any] = {
                "budget": budget,
                "category_mapping": SEMAS_CATEGORY_MAPPING,
            }
            if provider_id in granted:
                kwargs["data_use"] = granted[provider_id]
            registry[provider_id] = SemasPlaceProvider(**kwargs)  # type: ignore[arg-type]
    return registry


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.discovery",
        description="매장 수집 배치 러너 (LONG-RUN-01 D). 기본은 dry-run(호출·저장 없음).",
    )
    parser.add_argument("--region", default=None, help="지역 식별자(메타데이터)")
    parser.add_argument("--lat", type=float, default=None)
    parser.add_argument("--lon", type=float, default=None)
    parser.add_argument("--radius", type=int, default=800)
    parser.add_argument("--category", action="append", default=None)
    parser.add_argument("--provider", action="append", default=None)
    parser.add_argument(
        "--budget", type=int, default=None, help="실호출 시 필수(호출 예산)"
    )
    parser.add_argument(
        "--budget-ledger",
        default=None,
        help="실호출 예산 회계를 저장할 로컬 파일(선택; 생략 시 메모리에만 기록)",
    )
    parser.add_argument("--batch-id", default=None)
    parser.add_argument(
        "--real-call", action="store_true", help="실HTTP 호출(예산 필수)"
    )
    parser.add_argument(
        "--store", action="store_true", help="검증 통과 후보 저장(--real-call 필요)"
    )
    parser.add_argument("--collected-at", default=None, help="ISO-8601(기본 현재 UTC)")
    return parser


def _load_collected(value: str | None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("collected-at must be timezone-aware")
    return parsed


def main(argv: Sequence[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    real, store = bool(args.real_call), bool(args.store)
    dry = not (real or store)
    if args.lat is None or args.lon is None:
        print("input: --lat/--lon 필요", file=sys.stderr)
        return 2
    try:
        from app.discovery.contracts import Coordinate, StoreDiscoveryInput

        discovery = StoreDiscoveryInput(
            region_id=args.region or "unspecified",
            center=Coordinate(latitude=args.lat, longitude=args.lon),
            radius_m=args.radius,
            categories=tuple(args.category or ()),
            allowed_provider_ids=tuple(args.provider or ["synthetic"]),
        )
        collected = _load_collected(args.collected_at)
    except Exception as exc:  # noqa: BLE001 - 타입만 노출
        print(f"input: invalid ({type(exc).__name__})", file=sys.stderr)
        return 2
    budget = None
    if real:
        if not args.budget:
            print("real-call: --budget 필수", file=sys.stderr)
            return 2
        from app.discovery.http_budget import HttpBudget

        budget = HttpBudget(
            total_calls=args.budget,
            max_calls_per_second=1,
            max_concurrent=1,
            ledger_path=args.budget_ledger,
        )
    if store and not real:
        print("store: --real-call 필요(안전 모드 불변)", file=sys.stderr)
        return 2
    if store:
        from sqlalchemy.orm import Session

        from app.db.config import get_database_url
        from app.db.engine import create_db_engine
        from app.storage import StoreStorage

        try:
            store_engine = create_db_engine(get_database_url())
        except Exception as exc:  # noqa: BLE001 - 구조화 실패
            print(
                f"store: database unavailable ({type(exc).__name__})", file=sys.stderr
            )
            return 3
        store_session = Session(store_engine)
        store_sink = StoreStorage(store_session)
        store_engine = None
    else:
        store_sink = None

    wants_semas = "semas" in (args.provider or ["synthetic"])
    if real and wants_semas:
        if not store:
            print(
                "real-call: semas provider requires --store for the rights policy gate",
                file=sys.stderr,
            )
            return 2
        if not args.budget_ledger:
            print(
                "real-call: semas provider requires --budget-ledger (permanent accounting)",
                file=sys.stderr,
            )
            return 2
        if args.budget > 100:
            print(
                "real-call: cumulative provider budget must not exceed 100",
                file=sys.stderr,
            )
            return 2
    provider_rights: dict[str, DataUseRights] = {}
    if wants_semas and real and store:
        from app.discovery.semas_provider import DATASET_ID
        from app.storage.policy import (
            resolve_provider_purpose,
            resolve_provider_rights,
        )

        # 수집에 나서기 전에 수집(COLLECTION)과 저장(STORAGE)을 서로 다른
        # 목적 게이트로 각각 확인한다. 하나만 허용된 상태는 그 자체로
        # 수집·저장 권한이 아니므로 공급자는 UNKNOWN으로 남는다.
        storage_rights = resolve_provider_rights(
            store_session,
            provider_code="semas",
            dataset_identifier=DATASET_ID,
            at=datetime.now(UTC),
        )
        collection_policy, _collection_reason = resolve_provider_purpose(
            store_session,
            provider_code="semas",
            dataset_identifier=DATASET_ID,
            purpose=PolicyPurpose.COLLECTION,
            at=datetime.now(UTC),
        )
        supported = (
            storage_rights is DataUseRights.STORE_ALLOWED
            and collection_policy is not None
        )
        provider_rights["semas"] = (
            DataUseRights.STORE_ALLOWED if supported else DataUseRights.UNKNOWN
        )
    providers = _build_provider_registry(
        args.provider or ["synthetic"],
        budget=budget,
        rights=provider_rights,
    )
    report = Pipeline(providers=providers, store_sink=store_sink, page_budget=10).run(
        discovery,
        batch_id=args.batch_id or f"run-{collected.isoformat()}",
        collected_at=collected,
        dry_run=dry,
        real_calls=real,
        store=store,
        budget=budget,
    )
    print(
        f"batch={report.batch_id} dry_run={report.dry_run} real_calls={report.real_calls} store={report.store_enabled}"
    )
    for outcome in report.stages:
        line = f"  {outcome.stage}: {outcome.status}"
        if outcome.error_code:
            line += f" ({outcome.error_code})"
        if outcome.counts:
            line += " " + " ".join(f"{k}={v}" for k, v in outcome.counts.items())
        print(line)
    if store:
        store_session.close()
    return report.exit_code

"""배치 러너 테스트 (LONG-RUN-01 PART D.1/D.2, DB-free·네트워크-free).

- 기본 dry-run: 외부 호출 0·저장 0·단계 보고.
- 안전 모드: real_calls/store 없이 실호출·저장소 구성요소를 만들지 않는다.
- real_calls 인데 예산 없으면 호출 0 거부(구조화).
- registry 단계: 미등록 공급자 → 이후 단계 skipped·실패 보고.
- 합성 공급자 실모드 검색 → 후보 수/이슈 보고(네트워크 0).
- 저장은 저장 플래그 + 싱크 주입 시에만 호출된다.
- CLI: 예산 없는 --real-call·--real-call 없는 --store 는 런타임 거부(exit 2).
- 비밀정보·원본 미기록; 오류는 구조화 코드.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.discovery.contracts import Coordinate, DataUseRights, StoreDiscoveryInput
from app.discovery.providers import SyntheticPlaceProvider
from app.discovery.runner import Pipeline, _build_provider_registry, build_arg_parser
from app.discovery.runner import main as runner_main

_NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def _input(provider: str = "synthetic") -> StoreDiscoveryInput:
    return StoreDiscoveryInput(
        region_id="test-region",
        center=Coordinate(latitude=37.4979, longitude=127.0983),
        radius_m=800,
        allowed_provider_ids=(provider,),
    )


class _RecordingSink:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def store(self, result, *, batch_id, collected_at, source=None, commit=True):  # type: ignore[no-untyped-def]
        self.calls.append(batch_id)
        return SimpleNamespace(
            created=1, updated=0, unchanged=0, skipped=0, outcomes=()
        )


class _PartialSink:
    def store(self, result, *, batch_id, collected_at, source=None, commit=True):  # type: ignore[no-untyped-def]
        return SimpleNamespace(
            created=1, updated=0, unchanged=0, skipped=2, persisted=1
        )


class _BlockedSink:
    def store(self, result, *, batch_id, collected_at, source=None, commit=True):  # type: ignore[no-untyped-def]
        return SimpleNamespace(created=0, updated=0, unchanged=0, skipped=2)


def test_store_stage_distinguishes_partial_and_complete_blockage() -> None:
    partial = Pipeline(
        providers={"synthetic": SyntheticPlaceProvider()},
        store_sink=_PartialSink(),
    )
    report = partial.run(
        _input(),
        batch_id="b-partial",
        collected_at=_NOW,
        real_calls=True,
        store=True,
        budget=10,
    )
    stages = {outcome.stage: outcome for outcome in report.stages}
    assert stages["3.store"].status == "partial"
    assert stages["3.store"].error_code == "store.partially_blocked"
    assert not report.failed and report.partial
    assert report.exit_code == 2  # 부분 성공은 완전 실패(1)와 다른 종료 코드

    blocked = Pipeline(
        providers={"synthetic": SyntheticPlaceProvider()},
        store_sink=_BlockedSink(),
    )
    report = blocked.run(
        _input(),
        batch_id="b-blocked",
        collected_at=_NOW,
        real_calls=True,
        store=True,
        budget=10,
    )
    stages = {outcome.stage: outcome for outcome in report.stages}
    assert stages["3.store"].status == "blocked"
    assert stages["3.store"].error_code == "store.blocked"
    assert report.blocked
    assert report.exit_code == 1


def test_dry_run_is_default_and_makes_no_calls_or_stores() -> None:
    sink = _RecordingSink()
    pipeline = Pipeline(
        providers={"synthetic": SyntheticPlaceProvider()}, store_sink=sink
    )
    report = pipeline.run(_input(), batch_id="b-dry", collected_at=_NOW)
    assert report.dry_run and not report.real_calls and not report.store_enabled
    assert sink.calls == []
    stages = {outcome.stage: outcome for outcome in report.stages}
    assert stages["2.search"].status == "skipped"
    assert stages["3.store"].status == "skipped"
    assert not report.failed


def test_real_calls_without_budget_never_sends() -> None:
    pipeline = Pipeline(providers={"synthetic": SyntheticPlaceProvider()})
    report = pipeline.run(
        _input(), batch_id="b-nobudget", collected_at=_NOW, real_calls=True
    )
    assert report.failed
    stages = {outcome.stage: outcome for outcome in report.stages}
    assert stages["1.providers"].error_code == "budget.not_configured"
    assert stages["2.search"].status == "skipped"


def test_real_registered_provider_search_reports_candidates() -> None:
    pipeline = Pipeline(providers={"synthetic": SyntheticPlaceProvider()})
    report = pipeline.run(
        _input(), batch_id="b-search", collected_at=_NOW, real_calls=True, budget=10
    )
    assert not report.failed
    stages = {outcome.stage: outcome for outcome in report.stages}
    assert stages["2.search"].counts["candidates"] >= 1


def test_provider_registry_registers_explicit_ids() -> None:
    registry = _build_provider_registry(["synthetic", "semas"], budget=None)
    assert set(registry) == {"synthetic", "semas"}
    assert registry["semas"].provider_id == "semas"
    assert registry["semas"].data_use == DataUseRights.UNKNOWN


def test_provider_registry_uses_explicit_rights() -> None:
    registry = _build_provider_registry(
        ["semas"],
        budget=None,
        rights={"semas": DataUseRights.STORE_ALLOWED},
    )
    assert registry["semas"].data_use == DataUseRights.STORE_ALLOWED


def test_missing_provider_registered_registry_error() -> None:
    pipeline = Pipeline(providers={"synthetic": SyntheticPlaceProvider()})
    report = pipeline.run(
        _input("nope"),
        batch_id="b-missing",
        collected_at=_NOW,
        real_calls=True,
        budget=10,
    )
    assert report.failed
    stages = {outcome.stage: outcome for outcome in report.stages}
    assert stages["1.providers"].error_code == "registry.provider_missing"
    assert stages["2.search"].status == "skipped"


def test_store_only_with_store_flag_and_sink() -> None:
    sink = _RecordingSink()
    pipeline = Pipeline(
        providers={"synthetic": SyntheticPlaceProvider()}, store_sink=sink
    )
    pipeline.run(
        _input(), batch_id="b-nostore", collected_at=_NOW, real_calls=True, budget=10
    )
    assert sink.calls == []
    report = pipeline.run(
        _input(),
        batch_id="b-store",
        collected_at=_NOW,
        real_calls=True,
        store=True,
        budget=10,
    )
    assert sink.calls == ["b-store"]
    stages = {outcome.stage: outcome for outcome in report.stages}
    assert stages["3.store"].status == "ok"


def test_dry_run_rejects_real_flags() -> None:
    pipeline = Pipeline(providers={"synthetic": SyntheticPlaceProvider()})
    with pytest.raises(ValueError):
        pipeline.run(
            _input(), batch_id="b-x", collected_at=_NOW, dry_run=True, real_calls=True
        )


def test_cli_batch_defaults_and_flags() -> None:
    parser = build_arg_parser()
    args = parser.parse_args(["--lat", "37.5", "--lon", "127.1"])
    assert (
        args.radius == 800
        and not args.real_call
        and not args.store
        and args.budget is None
    )
    args = parser.parse_args(
        ["--lat", "37.5", "--lon", "127.1", "--real-call", "--budget", "5"]
    )
    assert args.real_call and args.budget == 5


def test_main_rejects_real_call_without_budget(
    capsys: pytest.CaptureFixture[str],
) -> None:
    rc = runner_main(["--lat", "37.5", "--lon", "127.1", "--real-call"])
    assert rc == 2
    assert "--budget" in capsys.readouterr().err


def test_main_rejects_store_without_real_call(
    capsys: pytest.CaptureFixture[str],
) -> None:
    rc = runner_main(["--lat", "37.5", "--lon", "127.1", "--store", "--budget", "5"])
    assert rc == 2
    assert "--real-call" in capsys.readouterr().err


def test_main_dry_run_reports_no_calls(capsys: pytest.CaptureFixture[str]) -> None:
    rc = runner_main(["--lat", "37.5", "--lon", "127.1"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "dry_run=True" in out
    assert "2.search: skipped" in out
    assert "3.store: skipped" in out

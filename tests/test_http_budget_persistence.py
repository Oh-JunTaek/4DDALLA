"""Persistent-ledger tests for HttpBudget (LOCAL-RUN-02 §A.2)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.discovery.http_budget import HttpBudget


def test_ledger_round_trip_keeps_cumulative_usage(tmp_path: Path) -> None:
    ledger = tmp_path / "budget.json"
    budget = HttpBudget(total_calls=10, max_calls_per_second=100, ledger_path=ledger)
    assert budget.remaining == 10
    assert budget.reserve() is True
    budget.release()
    restored = HttpBudget(total_calls=10, max_calls_per_second=100, ledger_path=ledger)
    assert restored.used == 1 and restored.remaining == 9
    assert restored.reserve() is True
    assert restored.used == 2
    assert json.loads(ledger.read_text(encoding="utf-8"))["used"] == 2
    restored.release()
    assert restored.reserve() is True
    restored.release()
    blocked = HttpBudget(total_calls=10, max_calls_per_second=100, ledger_path=ledger)
    assert blocked.remaining == 7 and blocked.reserve() is True


def test_ledger_initial_used_and_historical_capacity(tmp_path: Path) -> None:
    ledger = tmp_path / "budget.json"
    seed = HttpBudget(
        total_calls=10, max_calls_per_second=100, ledger_path=ledger, initial_used=3
    )
    assert seed.used == 3 and seed.remaining == 7
    assert seed.reserve() is True
    seed.release()
    assert seed.used == 4
    restored = HttpBudget(total_calls=10, max_calls_per_second=100, ledger_path=ledger)
    assert restored.used == 4 and restored.remaining == 6


def test_ledger_rejects_out_of_range_persisted_usage(tmp_path: Path) -> None:
    ledger = tmp_path / "budget.json"
    ledger.write_text('{"used": 20}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="persisted"):
        HttpBudget(total_calls=10, max_calls_per_second=100, ledger_path=ledger)


def test_ledger_rejects_invalid_payload(tmp_path: Path) -> None:
    ledger = tmp_path / "budget.json"
    ledger.write_text('{"used": "1"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="state"):
        HttpBudget(total_calls=10, max_calls_per_second=100, ledger_path=ledger)


def test_ledger_missing_after_init_is_not_reset(tmp_path: Path) -> None:
    ledger = tmp_path / "budget.json"
    budget = HttpBudget(total_calls=10, max_calls_per_second=100, ledger_path=ledger)
    assert budget.reserve() is True
    budget.release()
    ledger.unlink()
    # 운행 중 장부가 사라진 경우 메모리 값(1)으로 다시 만들지 않는다.
    with pytest.raises(ValueError, match="disappeared"):
        budget.reserve()


def test_ledger_in_memory_higher_than_disk_does_not_get_rewritten_down(
    tmp_path: Path,
) -> None:
    ledger = tmp_path / "budget.json"
    budget = HttpBudget(total_calls=10, max_calls_per_second=100, ledger_path=ledger)
    assert budget.reserve() is True
    budget.release()
    # Simulate an external writer that replaced the file with an older value.
    ledger.write_text(
        '{"version": 1, "total_calls": 10, "used": 1}\n', encoding="utf-8"
    )
    budget._used = 2  # same process saw a newer value than the replacement
    with pytest.raises(ValueError, match="decreased"):
        budget.reserve()


def test_independent_instance_sees_prior_usage(tmp_path: Path) -> None:
    ledger = tmp_path / "budget.json"
    first = HttpBudget(total_calls=10, max_calls_per_second=100, ledger_path=ledger)
    assert first.reserve() is True
    first.release()
    second = HttpBudget(total_calls=10, max_calls_per_second=100, ledger_path=ledger)
    assert second.used == 1
    assert second.reserve() is True
    assert json.loads(ledger.read_text(encoding="utf-8"))["used"] == 2

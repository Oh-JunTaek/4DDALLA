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
    seed = HttpBudget(total_calls=10, max_calls_per_second=100, ledger_path=ledger, initial_used=3)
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


def test_ledger_unreadable_does_not_reset_on_missing(tmp_path: Path) -> None:
    missing = tmp_path / "nested" / "budget.json"
    budget = HttpBudget(total_calls=1, max_calls_per_second=100, ledger_path=missing)
    assert budget.used == 0
    assert budget.reserve() is True
    assert missing.exists()
    budget.release()
    assert HttpBudget(total_calls=1, max_calls_per_second=100, ledger_path=missing).remaining == 0

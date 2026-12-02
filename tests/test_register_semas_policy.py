"""Regression test for the no-provider dry-run path of the policy bootstrap."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_MODULE_PATH = (
    Path(__file__).resolve().parents[1] / "scripts" / "register_semas_policy.py"
)


def _load_module():
    spec = importlib.util.spec_from_file_location(
        "register_semas_policy_under_test", _MODULE_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_dry_run_without_provider_does_not_lookup_a_none_id(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _load_module()
    calls: list[str] = []

    class _Session:
        def scalar(self, _query):
            return None

        def rollback(self) -> None:
            calls.append("rollback")

        def close(self) -> None:
            calls.append("close")

    class _Engine:
        def dispose(self) -> None:
            calls.append("dispose")

    monkeypatch.setattr(
        module, "get_database_url", lambda: "postgresql+psycopg://<redacted>"
    )
    monkeypatch.setattr(module, "create_db_engine", lambda _url: _Engine())
    monkeypatch.setattr(module, "Session", lambda _engine: _Session())
    monkeypatch.setattr(sys, "argv", ["register_semas_policy.py"])

    assert module.main() == 0
    output = capsys.readouterr().out
    assert "would create provider: semas" in output
    assert "would create policy version 1" in output
    assert calls == ["rollback", "close", "dispose"]

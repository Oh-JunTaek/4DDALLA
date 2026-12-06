"""CLI routing tests that do not touch a database or the network."""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.contracts.enums import PolicyPurpose
from app.discovery import source_poc_cli as cli
from app.discovery.source_poc import (
    CollectResult,
    PurposeDecision,
    RegisteredSource,
    ReviewedSource,
)


class FakeSession:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0
        self.closed = False

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1

    def close(self) -> None:
        self.closed = True

    def get(self, _model: object, _id: object) -> None:
        return None


class FakeEngine:
    def dispose(self) -> None:
        pass


def _fake_session(monkeypatch: pytest.MonkeyPatch) -> FakeSession:
    session = FakeSession()
    monkeypatch.setattr(cli, "create_db_engine", lambda _url: FakeEngine())
    monkeypatch.setattr(cli, "Session", lambda _engine: session)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://synthetic/db")
    return session


def test_register_cli_passes_method_and_finishes_after_output_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _fake_session(monkeypatch)
    calls: list[str] = []

    def fake_register(
        _session: object,
        *,
        url: str,
        channel_type: str,
        method: str,
        **kwargs: object,
    ) -> RegisteredSource:
        del url, channel_type, kwargs
        calls.append(method)
        return RegisteredSource(
            source_id=str(uuid4()),
            url="https://example.invalid/cli",
            channel_type="official_homepage",
            identity_status="REVIEW_REQUIRED",
            collection_permission="UNKNOWN",
        )

    monkeypatch.setattr(cli, "register_source", fake_register)
    monkeypatch.setattr(
        cli, "_print", lambda _obj: (_ for _ in ()).throw(RuntimeError())
    )
    assert (
        cli.main(
            [
                "register",
                "--url",
                "https://example.invalid/cli",
                "--brand-id",
                str(uuid4()),
                "--method",
                "RSS",
                "--evidence-ref",
                "cli-test",
            ]
        )
        == 0
    )
    assert calls == ["RSS"]
    assert session.commits == 1
    assert session.closed


def test_cli_review_reads_explicit_purpose_flags(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _fake_session(monkeypatch)
    seen: dict[str, object] = {}

    def fake_review(
        _session: object,
        *,
        source_id: str,
        verified: bool,
        collection_permission: str,
        **kwargs: object,
    ) -> ReviewedSource:
        del _session, verified, collection_permission
        seen["source_id"] = source_id
        seen["decisions"] = kwargs["purpose_decisions"]
        return ReviewedSource(
            source_id=source_id,
            identity_status="VERIFIED",
            collection_permission="ALLOWED",
            purposes=("COLLECTION",),
            purpose_decisions=(PurposeDecision(purpose="COLLECTION", allowed=True),),
        )

    monkeypatch.setattr(cli, "review_source", fake_review)
    source_id = str(uuid4())
    assert (
        cli.main(
            [
                "review",
                "--source-id",
                source_id,
                "--verified",
                "--collection",
                "ALLOWED",
                "--allow-purpose",
                "COLLECTION",
                "--deny-purpose",
                "PROCESSING",
            ]
        )
        == 0
    )
    assert seen
    assert seen["source_id"] == source_id
    decisions = seen["decisions"]
    assert isinstance(decisions, dict)
    assert decisions[PolicyPurpose.COLLECTION] is True
    assert decisions[PolicyPurpose.PROCESSING] is False
    assert session.commits == 1
    assert session.closed


def test_invalid_uuid_is_a_clear_cli_error(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _fake_session(monkeypatch)
    assert cli.main(["inspect", "--source-id", "not-a-uuid"]) == 2
    assert session.commits == 0


def test_live_command_requires_explicit_network_approval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _fake_session(monkeypatch)
    called = False

    def unexpected(**kwargs: object) -> None:
        nonlocal called
        del kwargs
        called = True

    monkeypatch.setattr(cli, "collect_approved_live_source", unexpected)
    assert cli.main(["collect-live", "--source-id", str(uuid4())]) == 2
    assert called is False
    assert session.commits == 0
    assert session.closed


def test_live_command_executes_after_confirmation(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _fake_session(monkeypatch)
    seen: dict[str, object] = {}

    def fake_collect(_session: object, **kwargs: object) -> CollectResult:
        seen.update(kwargs)
        return CollectResult(
            job_id="job",
            status="SUCCESS",
            version_id="version",
            extraction_job_id=None,
            issues=(),
        )

    monkeypatch.setattr(cli, "collect_approved_live_source", fake_collect)
    assert (
        cli.main(
            [
                "collect-live",
                "--source-id",
                str(uuid4()),
                "--worker-id",
                "operator",
                "--request-budget",
                "2",
                "--confirm-live-network",
            ]
        )
        == 0
    )
    assert seen["confirmed_live_network"] is True
    assert seen["worker_id"] == "operator"
    assert seen["request_budget"] == 2
    assert session.commits == 1
    assert session.closed

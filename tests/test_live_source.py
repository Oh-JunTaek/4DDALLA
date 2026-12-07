"""Tests for the operator-authorised live source boundary.

No real brand URL or upstream website is contacted.  The production
HttpContentFetcher only receives static/unit-level checks; the happy-path
plumbing test replaces the collector with an in-memory result.
"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.discovery.http_budget import HttpBudget
from app.discovery.live_source import (
    LIVE_MAX_REQUEST_ATTEMPTS,
    LiveCollectionError,
    build_http_fetcher,
    collect_approved_live_source,
)
from app.discovery.source_monitor import SUPPORTED_CONTENT_TYPES
from app.discovery.source_poc import CollectResult, InspectedSource


def test_live_network_is_disabled_by_default() -> None:
    with pytest.raises(LiveCollectionError, match="disabled"):
        collect_approved_live_source(
            SimpleNamespace(),
            source_id=str(uuid4()),
            worker_id="worker",
        )


def test_live_request_budget_cannot_exceed_the_round_limit() -> None:
    with pytest.raises(LiveCollectionError, match="budget"):
        collect_approved_live_source(
            object(),  # type: ignore[arg-type]
            source_id=str(uuid4()),
            worker_id="worker",
            request_budget=LIVE_MAX_REQUEST_ATTEMPTS + 1,
            confirmed_live_network=True,
        )


def test_builder_pins_the_registered_host_and_endpoint_limits() -> None:
    fetcher = build_http_fetcher(
        "https://www.example.test/path?x=1",
        HttpBudget(total_calls=LIVE_MAX_REQUEST_ATTEMPTS, max_calls_per_second=1.0),
    )
    assert fetcher.allowed_hosts == {"www.example.test"}
    assert fetcher.allowed_ports == {443}
    assert fetcher.max_bytes == 1_000_000
    assert fetcher.max_decompressed_bytes == 1_000_000
    assert fetcher.max_redirects == 3
    assert fetcher.require_https is True
    assert fetcher.allowed_content_types == frozenset(SUPPORTED_CONTENT_TYPES)


def test_builder_pins_default_port_on_http() -> None:
    fetcher = build_http_fetcher(
        "http://www.example.test/path",
        HttpBudget(total_calls=LIVE_MAX_REQUEST_ATTEMPTS, max_calls_per_second=1.0),
    )
    assert fetcher.allowed_ports == {80}


def test_builder_rejects_an_unapproved_port() -> None:
    with pytest.raises(LiveCollectionError, match="port"):
        build_http_fetcher(
            "https://www.example.test:8443/path",
            HttpBudget(total_calls=LIVE_MAX_REQUEST_ATTEMPTS, max_calls_per_second=1.0),
        )


def test_unapproved_source_never_builds_the_network_fetcher(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unready(_session: object, **_kwargs: object) -> InspectedSource:
        return InspectedSource(
            source_id=str(uuid4()),
            url="https://www.gong-cha.co.kr/brand/content/eventlist",
            channel_type="official_event_list",
            method="HTML",
            identity_status="REVIEW_REQUIRED",
            collection_permission="UNKNOWN",
            purposes=(),
            missing=(
                "officiality_not_verified",
                "collection_permission_not_allowed",
            ),
        )

    def network_fetcher(*_args: object) -> None:
        raise AssertionError("fetcher must not be built for an unready source")

    monkeypatch.setattr("app.discovery.live_source.inspect_source", unready)
    monkeypatch.setattr("app.discovery.live_source.build_http_fetcher", network_fetcher)

    with pytest.raises(LiveCollectionError, match="not ready"):
        collect_approved_live_source(
            object(),  # type: ignore[arg-type]
            source_id=str(uuid4()),
            worker_id="worker",
            confirmed_live_network=True,
        )


def test_missing_storage_permission_stops_before_fetching(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unready(_session: object, **_kwargs: object) -> InspectedSource:
        return InspectedSource(
            source_id=str(uuid4()),
            url="https://www.gong-cha.co.kr/brand/content/eventlist",
            channel_type="official_event_list",
            method="HTML",
            identity_status="VERIFIED",
            collection_permission="ALLOWED",
            purposes=("COLLECTION",),
            missing=("storage_purpose_missing",),
        )

    monkeypatch.setattr("app.discovery.live_source.inspect_source", unready)
    with pytest.raises(LiveCollectionError, match="storage_purpose_missing"):
        collect_approved_live_source(
            object(),  # type: ignore[arg-type]
            source_id=str(uuid4()),
            worker_id="worker",
            confirmed_live_network=True,
        )


def test_live_collection_requires_tls_before_any_fetcher(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def approved(_session: object, **_kwargs: object) -> InspectedSource:
        return InspectedSource(
            source_id=str(uuid4()),
            url="http://www.example.test/offer",
            channel_type="official_homepage",
            method="HTML",
            identity_status="VERIFIED",
            collection_permission="ALLOWED",
            purposes=(),
            missing=(),
        )

    def network_fetcher(*_args: object) -> None:
        raise AssertionError("HTTPS refusal must happen before fetcher construction")

    monkeypatch.setattr("app.discovery.live_source.inspect_source", approved)
    monkeypatch.setattr("app.discovery.live_source.build_http_fetcher", network_fetcher)

    with pytest.raises(LiveCollectionError, match="https"):
        collect_approved_live_source(
            object(),  # type: ignore[arg-type]
            source_id=str(uuid4()),
            worker_id="operator",
            confirmed_live_network=True,
        )


def test_ready_source_receives_live_limits_and_default_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, object] = {}

    def ready(_session: object, **_kwargs: object) -> InspectedSource:
        return InspectedSource(
            source_id=str(uuid4()),
            url="https://www.gong-cha.co.kr/brand/content/eventlist",
            channel_type="official_event_list",
            method="HTML",
            identity_status="VERIFIED",
            collection_permission="ALLOWED",
            purposes=(),
            missing=(),
        )

    def fake_collect_once(_session: object, **kwargs: object) -> CollectResult:
        calls.update(kwargs)
        return CollectResult(
            job_id="job",
            status="SUCCESS",
            version_id="version",
            extraction_job_id=None,
            issues=(),
        )

    monkeypatch.setattr("app.discovery.live_source.inspect_source", ready)
    monkeypatch.setattr("app.discovery.live_source.collect_once", fake_collect_once)

    builder_calls: list[str] = []

    def fake_fetcher_builder(url: str, budget: HttpBudget) -> object:
        builder_calls.append(url)
        assert budget.total == LIVE_MAX_REQUEST_ATTEMPTS
        assert budget.max_concurrent == 1
        return object()

    monkeypatch.setattr(
        "app.discovery.live_source.build_http_fetcher", fake_fetcher_builder
    )

    result = collect_approved_live_source(
        object(),  # type: ignore[arg-type]
        source_id=str(uuid4()),
        worker_id="operator",
        request_budget=2,
        confirmed_live_network=True,
    )

    assert result.status == "SUCCESS"
    assert builder_calls == ["https://www.gong-cha.co.kr/brand/content/eventlist"]
    assert calls["request_budget"] == 2
    assert calls["max_content_bytes"] == 1_000_000
    assert calls["worker_id"] == "operator"

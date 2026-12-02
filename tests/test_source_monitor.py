"""DB-free tests for the SourceMonitor engine (ENGINE_SPEC §5 implementation).

The tests focus on four boundaries: output is not a promotion decision, the
eligibility gate is enforcement rather than documentation, the transition table
is deterministic, and a transient failure is never collapsed into "content
disappeared".
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any

import pytest
from pydantic import ValidationError

from app.contracts.enums import (
    CollectionPermissionStatus,
    ExecutionStatus,
    MonitorChangeType,
    SourceIdentityStatus,
)
from app.discovery import (
    ContentAsset,
    FetchedContent,
    SourceMonitor,
    SourceMonitorInput,
    SourceState,
    SyntheticContentSource,
)
from app.discovery.providers import ProviderExecutionError
from app.discovery.source_monitor import (
    ISSUE_CONTENT_SIZE,
    ISSUE_CONTENT_TYPE,
    ISSUE_EMPTY_CONTENT,
    ISSUE_HTTP_ERROR,
    ISSUE_IDENTITY_UNVERIFIED,
    ISSUE_METHOD_NOT_ALLOWED,
    ISSUE_PERMISSION_DENIED,
    ISSUE_UNSAFE_FINAL_URL,
    normalize_html,
)

_SOURCE_ID = "11111111-1111-4111-8111-111111111111"
_URL = "https://example.com/official/offer"


def _input(
    *,
    identity_status: SourceIdentityStatus = SourceIdentityStatus.VERIFIED,
    permission: CollectionPermissionStatus = CollectionPermissionStatus.ALLOWED,
    **overrides: Any,
) -> SourceMonitorInput:
    return SourceMonitorInput(
        source_id=_SOURCE_ID,
        url=overrides.pop("url", _URL),
        method=overrides.pop("method", "HTML"),
        identity_status=identity_status,
        collection_permission=permission,
        **overrides,
    )


def _page(
    body: str,
    *,
    content_type: str = "text/html; charset=utf-8",
    assets: tuple[ContentAsset, ...] = (),
    signals: tuple[str, ...] = (),
) -> FetchedContent:
    return FetchedContent(
        url=_URL,
        content_type=content_type,
        body=body,
        assets=assets,
        extraction_signals=signals,
    )


def _run(source: SourceMonitorInput, pages: list[FetchedContent]) -> tuple[Any, Any]:
    fetcher = SyntheticContentSource(pages)
    return SourceMonitor(fetcher).execute(source), fetcher


def test_unverified_identity_and_unknown_permission_never_fetch() -> None:
    for kwargs, code in (
        (
            {"identity_status": SourceIdentityStatus.REVIEW_REQUIRED},
            ISSUE_IDENTITY_UNVERIFIED,
        ),
        ({"permission": CollectionPermissionStatus.UNKNOWN}, ISSUE_PERMISSION_DENIED),
        (
            {"permission": CollectionPermissionStatus.RESTRICTED},
            ISSUE_PERMISSION_DENIED,
        ),
    ):
        result, fetcher = _run(_input(**kwargs), [])
        assert result.status is ExecutionStatus.RESTRICTED
        assert result.change_type is None
        assert result.requires_extraction is False
        assert [issue.error_code for issue in result.issues] == [code]
        assert fetcher.requests == []


def test_unsafe_url_and_unsupported_method_are_blocked_before_fetch() -> None:
    for kwargs, code in (
        ({"url": "http://127.0.0.1/admin"}, "monitor.url_unsafe"),
        ({"method": "UNSAFE_BYPASS"}, ISSUE_METHOD_NOT_ALLOWED),
    ):
        result, fetcher = _run(_input(**kwargs), [])
        assert result.status is ExecutionStatus.RESTRICTED
        assert result.issues[0].error_code == code
        assert fetcher.requests == []


def test_first_fetch_is_new_and_sets_hash() -> None:
    result, fetcher = _run(
        _input(), [_page("<main><h1>  Official   offer </h1></main>")]
    )
    assert result.status is ExecutionStatus.SUCCESS
    assert result.change_type is MonitorChangeType.NEW
    assert result.previous_content_hash is None
    assert result.content_hash is not None
    expected = hashlib.sha256(
        normalize_html("<main><h1>Official offer</h1></main>").encode()
    ).hexdigest()
    assert result.content_hash == expected
    assert result.requires_extraction is True
    assert result.extraction_ref is not None
    assert result.extraction_ref.content_hash == result.content_hash
    assert result.issues == []
    assert fetcher.requests[0].method == "HTML"


def test_html_normalization_ignores_scripts_styles_and_whitespace() -> None:
    first = "<p>Offer <b>now</b></p><script>window.alert(1)</script>"
    second = "<p>Offer <b>now</b></p><!-- note --><style>.x{}</style>"
    assert normalize_html(first) == normalize_html(second) == "Offer now"


def test_unchanged_and_changed_content() -> None:
    result, fetcher = _run(
        _input(),
        [
            _page("<p>Offer 10%</p>"),
            _page("<p>Offer 10%</p>"),
            _page("<p>Offer 15%</p>"),
        ],
    )
    first = result
    assert first.change_type is MonitorChangeType.NEW
    state = SourceState(
        content_hash=first.content_hash,
        asset_hashes=first.asset_hashes,
        observed_at=first.observed_at,
        change_type=first.change_type,
    )
    repeated = SourceMonitor(fetcher).execute(_input(previous_state=state))
    assert repeated.status is ExecutionStatus.UNCHANGED
    assert repeated.change_type is None
    assert repeated.requires_extraction is False
    assert repeated.extraction_ref is None
    assert repeated.previous_content_hash == first.content_hash

    changed = SourceMonitor(fetcher).execute(
        _input(previous_state=SourceState(content_hash=first.content_hash))
    )
    assert changed.status is ExecutionStatus.SUCCESS
    assert changed.change_type is MonitorChangeType.UPDATED
    assert changed.content_hash != first.content_hash
    assert changed.requires_extraction is True
    assert changed.previous_content_hash == first.content_hash
    assert len(fetcher.requests) == 3


def test_asset_only_change_is_not_plain_unchanged() -> None:
    first = _page("<p>Offer</p>", assets=(ContentAsset(sha256="a" * 64),))
    second = _page("<p>Offer</p>", assets=(ContentAsset(sha256="b" * 64),))
    fetcher = SyntheticContentSource([first, second])
    monitor = SourceMonitor(fetcher)
    new = monitor.execute(_input())
    assert new.change_type is MonitorChangeType.NEW
    assert new.asset_hashes == ("a" * 64,)
    state = SourceState(content_hash=new.content_hash, asset_hashes=new.asset_hashes)
    changed = monitor.execute(_input(previous_state=state))
    assert changed.status is ExecutionStatus.SUCCESS
    assert changed.change_type is MonitorChangeType.ASSET_UPDATED
    assert changed.asset_hashes == ("b" * 64,)
    assert changed.requires_extraction is True


def test_transient_failure_does_not_end_the_monitor_or_signal_missing() -> None:
    class _Down:
        def __init__(self) -> None:
            self.requests: list[Any] = []

        def fetch(self, request: Any) -> FetchedContent:
            self.requests.append(request)
            raise ProviderExecutionError(
                "temporary upstream failure",
                provider_id="synthetic-content",
                error_code="transport.unavailable",
                retryable=True,
            )

    down = _Down()
    result = SourceMonitor(down).execute(_input())
    assert result.status is ExecutionStatus.FAILED
    assert result.change_type is None
    assert result.requires_extraction is False
    assert result.issues[0].error_code == "transport.unavailable"
    assert result.issues[0].retryable is True
    assert result.issues[0].error_code != MonitorChangeType.MISSING_FROM_LIST.value


def test_http_error_is_not_a_content_change() -> None:
    payload = _page("<p>old</p>")
    payload.http_status = 503
    result, _fetcher = _run(_input(), [payload])
    assert result.status is ExecutionStatus.FAILED
    assert result.change_type is None
    assert result.issues[0].error_code == ISSUE_HTTP_ERROR
    assert result.issues[0].retryable is True


def test_content_size_and_type_fail_closed() -> None:
    large = _page("x" * 32)
    result = SourceMonitor(
        SyntheticContentSource([large]), max_content_bytes=8
    ).execute(_input())
    assert result.status is ExecutionStatus.FAILED
    assert result.issues[0].error_code == ISSUE_CONTENT_SIZE

    attachment = _page("", content_type="image/png")
    attachment.body = None
    attachment.assets = (ContentAsset(sha256="c" * 64),)
    result = SourceMonitor(SyntheticContentSource([attachment])).execute(_input())
    assert result.status is ExecutionStatus.FAILED
    assert result.issues[0].error_code == ISSUE_CONTENT_TYPE


def test_empty_body_fails_closed() -> None:
    page = _page("")
    page.body = ""
    result, _ = _run(_input(), [page])
    assert result.status is ExecutionStatus.FAILED
    assert result.issues[0].error_code in {ISSUE_EMPTY_CONTENT, ISSUE_CONTENT_TYPE}


def test_unsafe_redirect_destination_is_not_followed() -> None:
    redirected = _page("<p>ok</p>")
    redirected.final_url = "http://169.254.169.254/latest/meta-data"
    result, _ = _run(_input(), [redirected])
    assert result.status is ExecutionStatus.FAILED
    assert result.issues[0].error_code == ISSUE_UNSAFE_FINAL_URL


def test_validation_of_state_and_budget() -> None:
    with pytest.raises(ValidationError):
        SourceMonitorInput(
            source_id=_SOURCE_ID,
            url=_URL,
            method="HTML",
            identity_status=SourceIdentityStatus.VERIFIED,
            collection_permission=CollectionPermissionStatus.ALLOWED,
            request_budget=0,
        )
    with pytest.raises(ValidationError):
        SourceState(observed_at=datetime(2026, 1, 1))
    with pytest.raises(ValidationError):
        SourceMonitorInput(
            source_id=_SOURCE_ID,
            url=_URL,
            method="HTML",
            identity_status=SourceIdentityStatus.VERIFIED,
            collection_permission=CollectionPermissionStatus.ALLOWED,
            request_budget=True,  # type: ignore[arg-type]
        )


def test_extracted_signal_is_not_a_promotion_decision() -> None:
    page = _page("<p>50%</p>", signals=("price_text",))
    result, _ = _run(_input(), [page])
    assert result.change_type is MonitorChangeType.NEW
    # The result exposes the fact of follow-up extraction, not a classification.
    assert result.requires_extraction is True
    assert not hasattr(result, "promotion")


def test_hash_is_stable_for_semantically_equivalent_markup() -> None:
    first, _ = _run(_input(), [_page("  <b>Hello</b>  world  ")])
    second, _ = _run(
        _input(), [_page("<div><span>Hello</span> <span>world</span></div>")]
    )
    assert first.content_hash == second.content_hash
    assert first.content_hash


def test_injected_fetch_is_the_only_collection_boundary() -> None:
    class _Capture:
        def __init__(self) -> None:
            self.requests: list[Any] = []

        def fetch(self, request: Any) -> FetchedContent:
            self.requests.append(request)
            return _page("<p>synthetic</p>")

    sink = _Capture()
    result = SourceMonitor(sink).execute(_input())
    assert result.status is ExecutionStatus.SUCCESS
    assert len(sink.requests) == 1
    assert sink.requests[0].max_bytes == 1_000_000


def test_sensor_key_is_not_part_of_the_input_contract() -> None:
    with pytest.raises(ValidationError):
        SourceMonitorInput(
            source_id=_SOURCE_ID,
            url=_URL,
            method="HTML",
            identity_status=SourceIdentityStatus.VERIFIED,
            collection_permission=CollectionPermissionStatus.ALLOWED,
            api_key="should-be-rejected",
        )

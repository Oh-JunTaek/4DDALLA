"""SourceMonitor engine — identity-safe, permission-gated content monitoring.

The engine is intentionally transport-agnostic.  It accepts an injected
``ContentFetcher``; the production network implementation is not added here and
no URL is opened by this module.  A synthetic, deterministic in-memory source
is provided for tests and for exercising the state machine.

The monitor is not the place where a promotion is decided.  Its output is a
content-version observation (hashes and a timestamp) plus an optional reference
for a later extraction step.  It never classifies a discount, and it never turns
a transient fetch failure into a ``MISSING_FROM_LIST`` or event-ending state.

Future transport implementations must add the checks documented in
``_observe``: DNS-rebinding/redirect destination checks, a hard response-size
ceiling, and an allow-list of content types.  ``URL safety`` is performed here
as a static check; no DNS resolution or network access happens in this module.
"""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from html import unescape
from typing import Protocol, runtime_checkable
from uuid import UUID, uuid4

from pydantic import Field, StrictInt, field_validator

from app.contracts.enums import (
    CollectionPermissionStatus,
    ErrorSeverity,
    ExecutionStatus,
    MonitorChangeType,
    SourceIdentityStatus,
)
from app.contracts.envelope import ContractModel, ExecutionIssue
from app.discovery.providers import ProviderExecutionError
from app.discovery.source_discovery import url_safety_issue

_MODULE = "source_monitor"

#: Methods covered by ENGINE_SPEC §2.  The value is an execution-mechanism
#: declaration, not a permission verdict; a source still needs ALLOWED rights.
SUPPORTED_COLLECTION_METHODS: frozenset[str] = frozenset(
    {
        "OFFICIAL_API",
        "RSS",
        "HTML",
        "WEBHOOK",
        "MERCHANT_SUBMISSION",
    }
)

#: Media families the monitor can parse as text.  Images are handled as separate
#: asset metadata; their binary payload is not downloaded or interpreted.
SUPPORTED_CONTENT_TYPES: dict[str, str] = {
    "application/atom+xml": "text",
    "application/json": "text",
    "application/rss+xml": "text",
    "application/xhtml+xml": "html",
    "application/xml": "text",
    "text/html": "html",
    "text/plain": "text",
    "text/xhtml": "html",
    "text/xml": "text",
}

ISSUE_IDENTITY_UNVERIFIED = "monitor.identity_unverified"
ISSUE_PERMISSION_DENIED = "monitor.permission_denied"
ISSUE_URL_UNSAFE = "monitor.url_unsafe"
ISSUE_METHOD_NOT_ALLOWED = "monitor.method_not_allowed"
ISSUE_HTTP_ERROR = "monitor.http_error"
ISSUE_CONTENT_TYPE = "monitor.content_type"
ISSUE_CONTENT_SIZE = "monitor.content_size"
ISSUE_EMPTY_CONTENT = "monitor.empty_content"
ISSUE_UNSAFE_FINAL_URL = "monitor.unsafe_final_url"
ISSUE_UNEXPECTED = "monitor.unexpected_error"

_COMMENT_RE = re.compile(r"(?s)<!--.*?-->")
_SCRIPT_STYLE_RE = re.compile(
    r"(?is)<(?:script|style)\b[^>]*>.*?</(?:script|style)\s*>"
)
_TAG_RE = re.compile(r"(?s)<[^>]+>")
_SPACE_RE = re.compile(r"\s+")


def _now() -> datetime:
    return datetime.now(UTC)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def normalize_html(body: str) -> str:
    """Return stable visible-text content for an HTML document.

    The normalization strips comments, script/style payloads, and tags, then
    collapses Unicode whitespace.  It is intentionally not a full rendering
    engine; comparison remains deterministic across runs and never executes
    JavaScript.
    """
    cleaned = _COMMENT_RE.sub(" ", body)
    cleaned = _SCRIPT_STYLE_RE.sub(" ", cleaned)
    cleaned = _TAG_RE.sub(" ", cleaned)
    return _SPACE_RE.sub(" ", unescape(cleaned)).strip()


def normalize_text(body: str) -> str:
    """Canonicalize plain text without changing its semantic characters."""
    normalized = body.replace("\r\n", "\n").replace("\r", "\n")
    return _SPACE_RE.sub(" ", normalized).strip()


class ContentAsset(ContractModel):
    """An image/attachment metadata item; no binary payload is retained."""

    sha256: str = Field(min_length=1)
    url: str | None = None
    content_type: str | None = None
    byte_length: int | None = Field(default=None, ge=0)

    @field_validator("sha256")
    @classmethod
    def _hash_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("sha256 must not be blank")
        return value


class ContentFetchRequest(ContractModel):
    """One bounded fetch request handed to the injected content source."""

    url: str = Field(min_length=1)
    method: str = Field(min_length=1)
    max_bytes: StrictInt = Field(default=1_000_000, gt=0)
    #: Actual HTTP attempts (initial request plus every redirect) permitted for
    #: this fetch.  It is not the extraction/analysis budget.
    request_budget: StrictInt = Field(default=1, ge=1)
    allowed_content_types: tuple[str, ...] = tuple(SUPPORTED_CONTENT_TYPES)


class FetchedContent(ContractModel):
    """One transport-neutral raw response; contains no decision."""

    url: str = Field(min_length=1)
    final_url: str | None = None
    http_status: int | None = None
    content_type: str | None = None
    body: str | None = None
    content_length: int | None = Field(default=None, ge=0)
    assets: tuple[ContentAsset, ...] = ()
    #: Fact strings supplied by the source/adapter (e.g. "price"). They are
    #: passed through; an unchanged hash never treats them as promotion proof.
    extraction_signals: tuple[str, ...] = ()

    @field_validator("url", "content_type")
    @classmethod
    def _not_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("value must not be blank")
        return value


@runtime_checkable
class ContentFetcher(Protocol):
    """Injectable collection boundary; the implementation owns its transport."""

    def fetch(self, request: ContentFetchRequest) -> FetchedContent:
        """Return one fetched document; failures should be structured errors."""
        raise NotImplementedError


class SourceState(ContractModel):
    """The last known content state, used only for change detection."""

    content_hash: str | None = None
    asset_hashes: tuple[str, ...] = ()
    observed_at: datetime | None = None
    change_type: MonitorChangeType | None = None

    @field_validator("observed_at")
    @classmethod
    def _aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("observed_at must be timezone-aware")
        return value


class SourceMonitorInput(ContractModel):
    """Validated monitoring request (ENGINE_SPEC §5 input surface)."""

    source_id: UUID
    store_id: UUID | None = None
    brand_id: UUID | None = None
    channel_type: str | None = None
    url: str = Field(min_length=1)
    method: str = Field(min_length=1)
    identity_status: SourceIdentityStatus
    collection_permission: CollectionPermissionStatus
    previous_state: SourceState | None = None
    #: Number of provider requests this run may spend; a positive integer is
    #: required before any fetch. Actual HTTP accounting remains in the
    #: transport budget rather than in this engine.
    request_budget: StrictInt = Field(default=1, ge=1)

    @field_validator("url")
    @classmethod
    def _blank_url(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("url must not be blank")
        return value

    @field_validator("method")
    @classmethod
    def _method_not_blank(cls, value: str) -> str:
        if not value.strip() or value != value.strip():
            raise ValueError(
                "method must be a non-blank value without outer whitespace"
            )
        return value


class ContentVersionRef(ContractModel):
    """Stable identity of one fetched content version (no classification)."""

    url: str = Field(min_length=1)
    content_hash: str = Field(min_length=1)
    content_type: str | None = None
    asset_hashes: tuple[str, ...] = ()
    observed_at: datetime


class SourceMonitorResult(ContractModel):
    """Output of :class:`SourceMonitor`; separate from promotion validity."""

    source_id: UUID
    store_id: UUID | None = None
    brand_id: UUID | None = None
    channel_type: str | None = None
    url: str
    status: ExecutionStatus
    change_type: MonitorChangeType | None = None
    previous_content_hash: str | None = None
    content_hash: str | None = None
    content_type: str | None = None
    asset_hashes: tuple[str, ...] = ()
    observed_at: datetime | None = None
    #: A distinct hash or a new asset makes follow-up extraction worth a new
    #: run; an UNCHANGED observation must not replay it.
    requires_extraction: bool = False
    extraction_signals: tuple[str, ...] = ()
    extraction_ref: ContentVersionRef | None = None
    issues: list[ExecutionIssue] = Field(default_factory=list)


class SyntheticContentSource:
    """Deterministic, in-memory content source for state-machine tests.

    A scripted sequence of responses models first discovery, an unchanged
    repeat, a changed page, and a transient failure without any network or file
    I/O. The sequence is consumed once; exhausting it is an error.
    """

    def __init__(
        self, responses: list[FetchedContent] | tuple[FetchedContent, ...]
    ) -> None:
        self._responses = list(responses)
        self._index = 0
        self.requests: list[ContentFetchRequest] = []

    def fetch(self, request: ContentFetchRequest) -> FetchedContent:
        self.requests.append(request)
        if self._index >= len(self._responses):
            raise ProviderExecutionError(
                "synthetic content source exhausted",
                provider_id="synthetic-content",
                error_code="synthetic_content_exhausted",
            )
        response = self._responses[self._index]
        self._index += 1
        return response


def _issue(
    code: str,
    *,
    run_id: UUID,
    job_id: UUID,
    reason: str,
    retryable: bool = False,
) -> ExecutionIssue:
    return ExecutionIssue(
        event_id=uuid4(),
        job_id=job_id,
        run_id=run_id,
        module=_MODULE,
        error_code=code,
        severity=ErrorSeverity.MEDIUM,
        occurred_at=_now(),
        retryable=retryable,
        fingerprint=f"{_MODULE}:{code}",
        redacted_context={"reason": reason},
    )


class SourceMonitor:
    """Permission-gated content monitor; collects nothing without a valid gate."""

    def __init__(
        self,
        content_source: ContentFetcher,
        *,
        max_content_bytes: int = 1_000_000,
    ) -> None:
        if (
            isinstance(max_content_bytes, bool)
            or not isinstance(max_content_bytes, int)
            or max_content_bytes <= 0
        ):
            raise ValueError("max_content_bytes must be a positive int")
        self.content_source = content_source
        self.max_content_bytes = max_content_bytes

    def execute(
        self,
        source: SourceMonitorInput,
        *,
        run_id: UUID | None = None,
        job_id: UUID | None = None,
    ) -> SourceMonitorResult:
        run_id = run_id or uuid4()
        job_id = job_id or uuid4()
        if source.identity_status is not SourceIdentityStatus.VERIFIED:
            return self._blocked(
                source,
                _issue(
                    ISSUE_IDENTITY_UNVERIFIED,
                    run_id=run_id,
                    job_id=job_id,
                    reason="officiality is not VERIFIED; no fetch attempted",
                ),
            )
        if source.collection_permission is not CollectionPermissionStatus.ALLOWED:
            return self._blocked(
                source,
                _issue(
                    ISSUE_PERMISSION_DENIED,
                    run_id=run_id,
                    job_id=job_id,
                    reason="collection permission is not ALLOWED; no fetch attempted",
                ),
            )
        if url_safety_issue(source.url) is not None:
            return self._blocked(
                source,
                _issue(
                    ISSUE_URL_UNSAFE,
                    run_id=run_id,
                    job_id=job_id,
                    reason="URL failed the static safety screen; no fetch attempted",
                ),
            )
        if source.method not in SUPPORTED_COLLECTION_METHODS:
            return self._blocked(
                source,
                _issue(
                    ISSUE_METHOD_NOT_ALLOWED,
                    run_id=run_id,
                    job_id=job_id,
                    reason="collection method is not in the permitted channel list",
                ),
            )

        try:
            payload = self.content_source.fetch(
                ContentFetchRequest(
                    url=source.url,
                    method=source.method,
                    max_bytes=self.max_content_bytes,
                )
            )
        except ProviderExecutionError as exc:
            return _failed_source(
                source,
                _issue(
                    exc.error_code,
                    run_id=run_id,
                    job_id=job_id,
                    reason="content provider raised a structured error; message withheld",
                    retryable=exc.retryable,
                ),
            )
        except Exception:  # noqa: BLE001 - bounded failure surface
            return _failed_source(
                source,
                _issue(
                    ISSUE_UNEXPECTED,
                    run_id=run_id,
                    job_id=job_id,
                    reason="content provider raised an unexpected error; message not propagated",
                ),
            )
        return self._observe(source, payload, run_id=run_id, job_id=job_id)

    def observe_response(
        self,
        source: SourceMonitorInput,
        payload: FetchedContent,
        *,
        run_id: UUID,
        job_id: UUID,
    ) -> SourceMonitorResult:
        """Classify one already-fetched response without a second fetch."""
        return self._observe(source, payload, run_id=run_id, job_id=job_id)

    @staticmethod
    def _blocked(
        source: SourceMonitorInput, issue: ExecutionIssue
    ) -> SourceMonitorResult:
        return _blocked(source, issue)

    @staticmethod
    def _failed_source(
        source: SourceMonitorInput, issue: ExecutionIssue
    ) -> SourceMonitorResult:
        return _failed_source(source, issue)

    def _observe(
        self,
        source: SourceMonitorInput,
        payload: FetchedContent,
        *,
        run_id: UUID,
        job_id: UUID,
    ) -> SourceMonitorResult:
        if payload.http_status is not None and not 200 <= payload.http_status < 300:
            retryable = payload.http_status == 429 or payload.http_status >= 500
            return _failed_source(
                source,
                _issue(
                    ISSUE_HTTP_ERROR,
                    run_id=run_id,
                    job_id=job_id,
                    reason="non-success HTTP status; no content parsed",
                    retryable=retryable,
                ),
            )
        if (
            payload.final_url is not None
            and payload.final_url != source.url
            and url_safety_issue(payload.final_url) is not None
        ):
            return _failed_source(
                source,
                _issue(
                    ISSUE_UNSAFE_FINAL_URL,
                    run_id=run_id,
                    job_id=job_id,
                    reason="response redirected to an unsafe destination",
                ),
            )

        media_type = (payload.content_type or "").split(";", 1)[0].strip().lower()
        if not media_type or media_type not in SUPPORTED_CONTENT_TYPES:
            return _failed_source(
                source,
                _issue(
                    ISSUE_CONTENT_TYPE,
                    run_id=run_id,
                    job_id=job_id,
                    reason="response content type is not readable as text",
                ),
            )
        body_text = payload.body or ""
        if not body_text and not payload.assets:
            return _failed_source(
                source,
                _issue(
                    ISSUE_EMPTY_CONTENT,
                    run_id=run_id,
                    job_id=job_id,
                    reason="response has neither text nor asset metadata",
                ),
            )
        body_bytes = len(body_text.encode("utf-8"))
        if body_bytes > self.max_content_bytes or (
            payload.content_length is not None
            and payload.content_length > self.max_content_bytes
        ):
            return _failed_source(
                source,
                _issue(
                    ISSUE_CONTENT_SIZE,
                    run_id=run_id,
                    job_id=job_id,
                    reason="response exceeds the configured byte ceiling",
                ),
            )

        family = SUPPORTED_CONTENT_TYPES[media_type]
        canonical = (
            normalize_html(body_text) if family == "html" else normalize_text(body_text)
        )
        content_hash = _digest(canonical)
        assets = tuple(sorted({asset.sha256 for asset in payload.assets}))

        prior = source.previous_state
        prior_hash = prior.content_hash if prior is not None else None
        prior_assets = set(prior.asset_hashes) if prior is not None else set()
        if prior_hash is None and not prior_assets:
            change_type: MonitorChangeType | None = MonitorChangeType.NEW
        elif content_hash == prior_hash and set(assets) == prior_assets:
            change_type = None
        elif content_hash == prior_hash:
            change_type = MonitorChangeType.ASSET_UPDATED
        else:
            change_type = MonitorChangeType.UPDATED
        status = (
            ExecutionStatus.UNCHANGED
            if change_type is None
            else ExecutionStatus.SUCCESS
        )
        requires_extraction = change_type is not None
        observed_at = _now()
        extraction_ref = None
        if requires_extraction:
            extraction_ref = ContentVersionRef(
                url=source.url,
                content_hash=content_hash,
                content_type=payload.content_type,
                asset_hashes=assets,
                observed_at=observed_at,
            )

        return SourceMonitorResult(
            source_id=source.source_id,
            store_id=source.store_id,
            brand_id=source.brand_id,
            channel_type=source.channel_type,
            url=source.url,
            status=status,
            change_type=change_type,
            previous_content_hash=prior_hash,
            content_hash=content_hash,
            content_type=payload.content_type,
            asset_hashes=assets,
            observed_at=observed_at,
            requires_extraction=requires_extraction,
            extraction_signals=payload.extraction_signals,
            extraction_ref=extraction_ref,
        )


def _result_without_content(
    source: SourceMonitorInput,
    status: ExecutionStatus,
    issue: ExecutionIssue,
) -> SourceMonitorResult:
    return SourceMonitorResult(
        source_id=source.source_id,
        store_id=source.store_id,
        brand_id=source.brand_id,
        channel_type=source.channel_type,
        url=source.url,
        status=status,
        change_type=None,
        previous_content_hash=(
            source.previous_state.content_hash
            if source.previous_state is not None
            else None
        ),
        content_hash=None,
        content_type=None,
        observed_at=None,
        requires_extraction=False,
        extraction_signals=(),
        extraction_ref=None,
        issues=[issue],
    )


def _blocked(source: SourceMonitorInput, issue: ExecutionIssue) -> SourceMonitorResult:
    return _result_without_content(source, ExecutionStatus.RESTRICTED, issue)


def _failed_source(
    source: SourceMonitorInput, issue: ExecutionIssue
) -> SourceMonitorResult:
    return _result_without_content(source, ExecutionStatus.FAILED, issue)


__all__ = [
    "ISSUE_CONTENT_SIZE",
    "ISSUE_CONTENT_TYPE",
    "ISSUE_EMPTY_CONTENT",
    "ISSUE_HTTP_ERROR",
    "ISSUE_IDENTITY_UNVERIFIED",
    "ISSUE_METHOD_NOT_ALLOWED",
    "ISSUE_PERMISSION_DENIED",
    "ISSUE_UNEXPECTED",
    "ISSUE_UNSAFE_FINAL_URL",
    "ISSUE_URL_UNSAFE",
    "SUPPORTED_COLLECTION_METHODS",
    "SUPPORTED_CONTENT_TYPES",
    "ContentAsset",
    "ContentFetchRequest",
    "ContentFetcher",
    "ContentVersionRef",
    "FetchedContent",
    "SourceMonitor",
    "SourceMonitorInput",
    "SourceMonitorResult",
    "SourceState",
    "SyntheticContentSource",
    "normalize_html",
    "normalize_text",
]

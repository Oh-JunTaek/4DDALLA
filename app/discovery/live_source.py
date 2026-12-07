"""Operator-authorised live HTTP collection boundary.

This module is the only bridge between the local command surface and the real
network transport.  It deliberately refuses any call unless the caller passes
an explicit approval flag, and it derives the transport allow-list from the
canonical URL of the registered source instead of accepting an arbitrary
host from the command line.

The granted request budget is a run-wide ceiling: one budget object reserves a
slot before every HTTP attempt (including each redirect) and is released after
that attempt.  A retry is not implemented here; adding one would require an
explicit design change because retries must consume the same budget.
"""

from __future__ import annotations

from collections.abc import Iterable
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy.orm import Session

from app.discovery.http_budget import HttpBudget
from app.discovery.http_transport import HttpContentFetcher
from app.discovery.source_discovery import url_safety_issue
from app.discovery.source_monitor import SUPPORTED_CONTENT_TYPES
from app.discovery.source_poc import (
    CollectResult,
    PocError,
    collect_once,
    inspect_source,
)

#: A single approved source-collection round can spend at most 20 HTTP attempts.
LIVE_MAX_REQUEST_ATTEMPTS = 20
#: Keep the source's existing one-attempt serial pacing; no new burst path.
LIVE_REQUESTS_PER_SECOND = 1.0
LIVE_MAX_CONCURRENT_REQUESTS = 1
#: The compressed and decoded representations are each capped at this many bytes.
LIVE_MAX_RESPONSE_BYTES = 1_000_000
LIVE_MAX_REDIRECTS = 3


class LiveCollectionError(PocError):
    """A live-collection safety or approval precondition failed."""


def _validate_live_url(url: str) -> tuple[str, int]:
    """Return the exact host and port a live fetch may use for *url*.

    Redirects are still constrained by the transport's allow-list; they are not
    a mechanism for expanding the approval to a second host. The transport is
    additionally built with ``require_https`` so a redirect cannot downgrade the
    operator's live request to cleartext HTTP.
    """
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        default_port = 443 if parsed.scheme == "https" else 80
        port = parsed.port if parsed.port is not None else default_port
    except ValueError as exc:
        raise LiveCollectionError("live source URL is malformed") from exc
    if url_safety_issue(url) is not None:
        raise LiveCollectionError("live source URL failed the static safety screen")
    if parsed.scheme not in {"http", "https"} or not host:
        raise LiveCollectionError("live source URL must use http or https with a host")
    if parsed.username is not None or parsed.password is not None:
        raise LiveCollectionError("live source URL must not carry credentials")
    if port not in {80, 443}:
        raise LiveCollectionError("live source URL must use port 80 or 443")
    return host.rstrip(".").casefold(), port


def build_http_fetcher(
    source_url: str,
    budget: HttpBudget,
    *,
    require_https: bool = True,
    allowed_content_types: Iterable[str] | None = tuple(SUPPORTED_CONTENT_TYPES),
) -> HttpContentFetcher:
    """Build the concrete live fetcher for one already-authorised source URL."""
    host, port = _validate_live_url(source_url)
    return HttpContentFetcher(
        allowed_hosts={host},
        allowed_ports={port},
        max_redirects=LIVE_MAX_REDIRECTS,
        max_bytes=LIVE_MAX_RESPONSE_BYTES,
        max_decompressed_bytes=LIVE_MAX_RESPONSE_BYTES,
        budget=budget,
        require_https=require_https,
        allowed_content_types=allowed_content_types,
    )


def collect_approved_live_source(
    session: Session,
    *,
    source_id: str | UUID,
    worker_id: str,
    request_budget: int = LIVE_MAX_REQUEST_ATTEMPTS,
    execution_key: str | None = None,
    confirmed_live_network: bool = False,
) -> CollectResult:
    """Collect one registered review-approved source through the live network.

    ``confirmed_live_network=False`` is the default and fails before any source
    inspection or URL validation.  The explicit status is intentionally not
    persisted as a permission; it is an operator acknowledgement for this one
    invocation.
    """
    if not confirmed_live_network:
        raise LiveCollectionError(
            "live network collection is disabled; explicit approval is required"
        )
    if (
        isinstance(request_budget, bool)
        or not isinstance(request_budget, int)
        or not 1 <= request_budget <= LIVE_MAX_REQUEST_ATTEMPTS
    ):
        raise LiveCollectionError(
            f"live request budget must be an integer between 1 and {LIVE_MAX_REQUEST_ATTEMPTS}"
        )

    source = inspect_source(
        session,
        source_id=source_id,
        request_budget=request_budget,
    )
    if source.missing:
        raise LiveCollectionError(
            "live source is not ready: " + ", ".join(source.missing)
        )
    if urlsplit(source.url).scheme.casefold() != "https":
        raise LiveCollectionError(
            "live collection requires an https:// registered source URL"
        )

    active_budget = HttpBudget(
        total_calls=LIVE_MAX_REQUEST_ATTEMPTS,
        max_calls_per_second=LIVE_REQUESTS_PER_SECOND,
        max_concurrent=LIVE_MAX_CONCURRENT_REQUESTS,
    )
    fetcher = build_http_fetcher(source.url, active_budget)

    return collect_once(
        session,
        source_id=source_id,
        worker_id=worker_id,
        request_budget=request_budget,
        execution_key=execution_key,
        fetcher=fetcher,
        max_content_bytes=LIVE_MAX_RESPONSE_BYTES,
    )

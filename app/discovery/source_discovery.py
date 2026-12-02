"""SourceDiscovery engine — execution logic (DB-free, no network).

Implements the ``Docs/ENGINE_SPEC.md`` §4 rules on top of the contracts in
``source_contracts``:

- registry validation; one logical search per registered provider;
- URL safety screening (pure) before candidate material leaves the engine;
- same-title collision and exact-URL duplicate flags are review evidence,
  never identity verdicts or merges;
- officiality is never auto-judged: candidates default to
  ``SourceIdentityStatus.REVIEW_REQUIRED``; ranking, name similarity and model
  confidence are not verdict evidence;
- ``CollectionPermissionStatus`` never defaults to ``ALLOWED`` — unconfirmed
  or non-allowed status is recorded and flagged for review;
- provider failures become structured issues (messages never leak);
- no crawling/collection here — ``SourceMonitor`` collects under an
  ``ALLOWED`` verdict.

Fixtures model policy states as test data — not claims about any real
provider.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from ipaddress import ip_address
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from app.contracts.enums import (
    CollectionPermissionStatus,
    ErrorSeverity,
    ExecutionStatus,
    SourceIdentityStatus,
)
from app.contracts.envelope import ExecutionIssue
from app.discovery.permission_gate import SearchPermissionGate
from app.discovery.providers import ProviderExecutionError
from app.discovery.source_contracts import (
    DEFAULT_SOURCE_CONTRACT_VERSION,
    SEARCH_PERMISSION_DENIED,
    SOURCE_DUPLICATE_URL,
    SOURCE_NAME_COLLISION,
    SOURCE_PERMISSION_NOT_ALLOWED,
    SOURCE_URL_UNSAFE,
    SourceCandidate,
    SourceDiscoveryInput,
    SourceDiscoveryResult,
    SourceEvidenceKind,
    SourceSearchHit,
    SourceSearchPage,
    SourceSearchProvider,
    SourceSearchRequest,
)

_MODULE = "source_discovery"

#: Deterministic fixture hits (reserved ``example.com`` — never fetched).
SYNTHETIC_SOURCE_HITS: tuple[SourceSearchHit, ...] = (
    SourceSearchHit(
        url="https://example.com/cafes/origin",
        title="Origin Café",
        snippet="동네 카페 · 공식 소개",
    ),
    SourceSearchHit(
        url="https://example.com/stores/branch-two",
        title="Origin Café Branch Two",
        snippet="지점 안내",
    ),
)


def url_safety_issue(url: str) -> str | None:
    """Screen a URL as candidate material (pure; no network or DNS).

    Rejects non-strings/empties, whitespace or control characters, non-http(s)
    schemes, missing/invalid hosts and ports, credentials, and hosts that are
    literally loopback/private/link-local/reserved (including ``localhost`` and
    IPv6 internal ranges). A hostname that merely *resolves* to an internal
    address is NOT resolvable here — DNS re-validation, redirect and
    final-connection checks belong to the future SourceMonitor transport
    boundary (no network in this engine).
    """
    if not isinstance(url, str) or not url:
        return SOURCE_URL_UNSAFE
    if any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in url):
        return SOURCE_URL_UNSAFE
    try:
        parts = urlsplit(url)
        host = parts.hostname
        parts.port  # noqa: B018 - raises ValueError for invalid/out-of-range port
    except ValueError:
        return SOURCE_URL_UNSAFE
    if parts.scheme.lower() not in ("http", "https"):
        return SOURCE_URL_UNSAFE
    if not parts.netloc or not host:
        return SOURCE_URL_UNSAFE
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        return SOURCE_URL_UNSAFE
    if _host_is_disallowed(host):
        return SOURCE_URL_UNSAFE
    return None


def _host_is_disallowed(host: str) -> bool:
    """Loopback/private/link-local/reserved literal, or ``localhost`` family."""
    normalized = host.rstrip(".")
    if normalized == "localhost" or normalized.endswith(".localhost"):
        return True
    try:
        address = ip_address(normalized)
    except ValueError:
        return False  # a name, not a literal — no DNS here (see boundary note)
    return (
        address.is_loopback
        or address.is_private
        or address.is_link_local
        or address.is_unspecified
        or address.is_reserved
    )


def _normalized_title(title: str | None) -> str | None:
    if title is None:
        return None
    normalized = " ".join(title.split()).casefold()
    return normalized or None


def candidate_requires_review(
    *,
    status: SourceIdentityStatus,
    permission: CollectionPermissionStatus,
    url_issue: str | None,
    collision: bool,
) -> bool:
    """Review is mandatory unless every gate is affirmatively satisfied."""
    return (
        status != SourceIdentityStatus.VERIFIED
        or permission != CollectionPermissionStatus.ALLOWED
        or url_issue is not None
        or collision
    )


def _issue(
    code: str,
    *,
    run_id: UUID,
    job_id: UUID,
    provider_id: str,
    reason: str,
    retryable: bool = False,
) -> ExecutionIssue:
    """Structured, redacted issue record for engine-side findings."""
    return ExecutionIssue(
        event_id=uuid4(),
        job_id=job_id,
        run_id=run_id,
        module=_MODULE,
        error_code=code,
        severity=ErrorSeverity.MEDIUM,
        occurred_at=datetime.now(UTC),
        retryable=retryable,
        fingerprint=f"{provider_id}:{code}",
        redacted_context={"provider_id": provider_id, "reason": reason},
    )


def _provider_issue(
    exc: ProviderExecutionError, *, run_id: UUID, job_id: UUID
) -> ExecutionIssue:
    """Convert a provider failure into an issue without leaking its message."""
    return _issue(
        exc.error_code,
        run_id=run_id,
        job_id=job_id,
        provider_id=exc.provider_id,
        reason="provider_error",
        retryable=exc.retryable,
    )


def _check_page_contract(provider: SourceSearchProvider, page: object) -> None:
    """Provider/version consistency of returned pages (engine-side gate)."""
    if not isinstance(page, SourceSearchPage):
        raise ProviderExecutionError(
            "page contract violation",
            provider_id=provider.provider_id,
            error_code="page_contract_violation",
        )
    if page.provider_id != provider.provider_id:
        raise ProviderExecutionError(
            "page provider_id mismatch",
            provider_id=provider.provider_id,
            error_code="provider_id_mismatch",
        )
    if page.contract_version != provider.contract_version:
        raise ProviderExecutionError(
            "page contract_version mismatch",
            provider_id=provider.provider_id,
            error_code="contract_version_mismatch",
        )


@dataclass(frozen=True, slots=True)
class SyntheticSourceSearchProvider:
    """Deterministic in-memory search double: no network, files or randomness."""

    provider_id: str = "synthetic-source"
    contract_version: str = DEFAULT_SOURCE_CONTRACT_VERSION
    hits: tuple[SourceSearchHit, ...] = SYNTHETIC_SOURCE_HITS

    def __post_init__(self) -> None:
        if not self.provider_id:
            raise ValueError("provider_id must not be empty")

    def search(self, request: SourceSearchRequest) -> SourceSearchPage:
        return SourceSearchPage(
            provider_id=self.provider_id,
            contract_version=self.contract_version,
            hits=self.hits,
        )


def _planned_terms(terms: tuple[str, ...]) -> tuple[str, ...]:
    """Deterministic query plan: preserve input order, drop exact repeats.

    No reordering/merging beyond the exact-duplicate rule — a plan must be
    reproducible from the cleared input alone.
    """
    return tuple(dict.fromkeys(terms))


class SourceDiscovery:
    """Provider-agnostic discovery engine; built with a provider registry.

    No provider quota is invented: terms come only from the permission-cleared
    input, the engine enforces its *logical* search budget (declared scopes),
    and actual HTTP accounting stays provider/adapter-owned (OPEN-005).
    """

    def __init__(
        self,
        providers: Mapping[str, SourceSearchProvider],
        permission_gate: SearchPermissionGate | None = None,
    ) -> None:
        for provider_id, provider in providers.items():
            if provider.provider_id != provider_id:
                raise ValueError(
                    f"registry key {provider_id!r} does not match "
                    f"provider_id {provider.provider_id!r}"
                )
        self._providers = dict(providers)
        #: Optional pre-call policy edge.  Validation-only wiring (the direct
        #: unit form) leaves it ``None``; production wiring must pass one so
        #: an unregistered/amended provider cannot leak a search request.
        self._permission_gate = permission_gate

    def execute(
        self,
        discovery_input: SourceDiscoveryInput,
        *,
        run_id: UUID | None = None,
        job_id: UUID | None = None,
    ) -> SourceDiscoveryResult:
        """Run one discovery: validated input in, candidates/issues out."""
        if run_id is None:
            run_id = uuid4()
        if job_id is None:
            job_id = uuid4()
        if not self._providers:
            raise ValueError("no source search provider registered")

        terms = _planned_terms(discovery_input.authorized_terms)
        hits: list[tuple[str, SourceSearchHit]] = []
        issues: list[ExecutionIssue] = []
        provider_ids = tuple(self._providers)
        completed = failed = blocked = incomplete = 0
        skipped_over_budget = 0
        budget_left = discovery_input.search_budget

        for provider_id, provider in self._providers.items():
            if self._permission_gate is not None:
                try:
                    gate_denied = not self._permission_gate.allows(provider_id)
                except Exception:  # noqa: BLE001 - gate failure must not leak
                    gate_denied = True
                if gate_denied:
                    blocked += 1
                    issues.append(
                        _issue(
                            SEARCH_PERMISSION_DENIED,
                            run_id=run_id,
                            job_id=job_id,
                            provider_id=provider_id,
                            reason="provider was not permitted for a pre-call search",
                        )
                    )
                    continue
            if budget_left is not None:
                if budget_left <= 0:
                    skipped_over_budget += 1
                    incomplete += 1
                    continue
                budget_left -= 1
            try:
                page = provider.search(SourceSearchRequest(terms=terms))
                _check_page_contract(provider, page)
            except ProviderExecutionError as exc:
                failed += 1
                issues.append(_provider_issue(exc, run_id=run_id, job_id=job_id))
                continue
            except Exception:  # noqa: BLE001 - non-propagation requirement
                failed += 1
                issues.append(
                    _issue(
                        "source.provider_unexpected_error",
                        run_id=run_id,
                        job_id=job_id,
                        provider_id=provider_id,
                        reason="provider raised an unexpected error; message not propagated",
                    )
                )
                continue
            completed += 1
            for hit in page.hits:
                hits.append((provider_id, hit))

        if skipped_over_budget:
            issues.append(
                _issue(
                    "source.search_budget_exhausted",
                    run_id=run_id,
                    job_id=job_id,
                    provider_id="engine",
                    reason=(
                        f"declared logical search budget exhausted; "
                        f"{skipped_over_budget} provider scope(s) not searched"
                    ),
                    retryable=True,
                )
            )

        # Existing official links are candidate material too (링크 존재 ≠ 판정).
        seeds: list[str] = list(discovery_input.official_links)

        # Raw, pre-merge material: (provider_id | None for seeds, title, evidence, url).
        raw: list[tuple[str | None, str | None, SourceEvidenceKind, str]] = [
            (provider_id, hit.title, SourceEvidenceKind.PROVIDER_SEARCH_HIT, hit.url)
            for provider_id, hit in hits
        ]
        raw += [
            (None, None, SourceEvidenceKind.EXISTING_OFFICIAL_LINK, url)
            for url in seeds
        ]

        # URL safety screen, same-title collisions, exact-URL repeats — all
        # recorded as review evidence; nothing is merged, nothing is auto-judged.
        flagged: dict[int, str] = {}
        urls: dict[str, list[int]] = {}
        titles: dict[str, list[int]] = {}
        for index, (provider_id, title, evidence, url) in enumerate(raw):
            issue_code = url_safety_issue(url)
            if issue_code is not None:
                flagged[index] = issue_code
            urls.setdefault(url, []).append(index)
            normalized = _normalized_title(title)
            if normalized is not None:
                titles.setdefault(normalized, []).append(index)

        collision: set[int] = set()
        for indices in titles.values():
            if len(indices) > 1:
                collision.update(indices)
        duplicate: set[int] = set()
        for indices in urls.values():
            if len(indices) > 1:
                duplicate.update(indices)

        candidates: list[SourceCandidate] = []
        hit_channels = {
            (provider_id, hit.url): hit.channel_hint for provider_id, hit in hits
        }
        for index, (provider_id, title, evidence, url) in enumerate(raw):
            issue_code = flagged.get(index)
            review_flags: list[str] = []
            if index in collision:
                review_flags.append(SOURCE_NAME_COLLISION)
            if index in duplicate:
                review_flags.append(SOURCE_DUPLICATE_URL)
            candidates.append(
                SourceCandidate(
                    store_id=discovery_input.store_id,
                    brand_id=discovery_input.brand_id,
                    url=url,
                    found_at=datetime.now(UTC),
                    searched_terms=terms if provider_id is not None else (),
                    evidence=(evidence,),
                    source_ref=None,
                    discovered_by_provider_id=provider_id,
                    channel_hint=hit_channels.get((provider_id, url))
                    if provider_id is not None
                    else None,
                    source_identity_status=SourceIdentityStatus.REVIEW_REQUIRED,
                    collection_permission=CollectionPermissionStatus.UNKNOWN,
                    url_safety_issue=issue_code,
                    review_flags=tuple(review_flags),
                    requires_review=candidate_requires_review(
                        status=SourceIdentityStatus.REVIEW_REQUIRED,
                        permission=CollectionPermissionStatus.UNKNOWN,
                        url_issue=issue_code,
                        collision=index in collision or index in duplicate,
                    ),
                )
            )

        candidates.sort(key=lambda c: (c.url, str(c.candidate_id)))

        for index, code in flagged.items():
            provider_id, _title, _evidence, _url = raw[index]
            issues.append(
                _issue(
                    code,
                    run_id=run_id,
                    job_id=job_id,
                    provider_id=provider_id or "engine",
                    reason="URL failed the safety screen; recorded for review",
                )
            )

        # A non-ALLOWED (default UNKNOWN) permission is never auto-cleared.
        for candidate in candidates:
            issues.append(
                _issue(
                    SOURCE_PERMISSION_NOT_ALLOWED,
                    run_id=run_id,
                    job_id=job_id,
                    provider_id="engine",
                    reason=(
                        "collection permission not ALLOWED; recorded for review, "
                        "never assumed"
                    ),
                )
            )

        for indices in titles.values():
            if len(indices) > 1:
                issues.append(
                    _issue(
                        SOURCE_NAME_COLLISION,
                        run_id=run_id,
                        job_id=job_id,
                        provider_id="engine",
                        reason="same-title candidates marked for review; not merged",
                    )
                )
        for indices in urls.values():
            if len(indices) > 1:
                issues.append(
                    _issue(
                        SOURCE_DUPLICATE_URL,
                        run_id=run_id,
                        job_id=job_id,
                        provider_id="engine",
                        reason="duplicate URL candidates marked for review; not merged",
                    )
                )

        if provider_ids and blocked == len(provider_ids):
            # No provider was eligible for a call; ordinary non-results must
            # not be confused with a successful empty search.
            status = ExecutionStatus.RESTRICTED
        elif completed == 0:
            if failed or skipped_over_budget:
                status = ExecutionStatus.FAILED
            elif blocked:
                status = ExecutionStatus.PARTIAL
            else:
                status = ExecutionStatus.SUCCESS
        elif failed or skipped_over_budget or blocked:
            status = ExecutionStatus.PARTIAL
        else:
            status = ExecutionStatus.SUCCESS

        return SourceDiscoveryResult(
            store_id=discovery_input.store_id,
            brand_id=discovery_input.brand_id,
            status=status,
            candidates=candidates,
            issues=issues,
        )

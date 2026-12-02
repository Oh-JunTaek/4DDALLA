"""DB-free tests for the SourceDiscovery engine (LONG-RUN-01 PART E / §4).

No Docker/PostgreSQL/network: structural doubles and the synthetic search
provider exercise validation, URL screening, collision/duplicate flags,
provider-contract and error paths. Fixture statuses are test data modelling
policy states — not claims about any real provider.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.contracts.enums import (
    CollectionPermissionStatus,
    ExecutionStatus,
    SourceIdentityStatus,
)
from app.discovery import (
    SEARCH_PERMISSION_DENIED,
    SYNTHETIC_SOURCE_HITS,
    SourceCandidate,
    SourceDiscovery,
    SourceDiscoveryInput,
    SourceEvidenceKind,
    SourceSearchHit,
    SourceSearchPage,
    SourceSearchRequest,
    SyntheticSourceSearchProvider,
    build_source_discovery_input,
    candidate_requires_review,
    url_safety_issue,
)
from app.discovery.providers import ProviderExecutionError
from app.storage.read import StoreView

_STORE_ID = UUID("11111111-1111-4111-8111-111111111111")
_BRAND_ID = UUID("22222222-2222-4222-8222-222222222222")
_UNSAFE = "source.url_unsafe"
_PERMISSION = "source.permission_not_allowed"


def make_input(
    *,
    terms: tuple[str, ...] = ("origin",),
    official_links: tuple[str, ...] = (),
    budget: int | None = None,
) -> SourceDiscoveryInput:
    return SourceDiscoveryInput(
        store_id=_STORE_ID,
        brand_id=_BRAND_ID,
        authorized_terms=terms,
        official_links=official_links,
        search_budget=budget,
    )


class _RecordingProvider:
    """Structural double: records requests, can fail, can misbehave."""

    contract_version = "1.0.0"

    def __init__(
        self,
        *,
        provider_id: str = "synthetic-source",
        hits: tuple[SourceSearchHit, ...] = SYNTHETIC_SOURCE_HITS,
        error: ProviderExecutionError | None = None,
        version: str = "1.0.0",
        page_provider_id: str | None = None,
        page_version: str | None = None,
    ) -> None:
        self.provider_id = provider_id
        self.contract_version = version
        self.hits = hits
        self.error = error
        self.page_provider_id = page_provider_id
        self.page_version = page_version
        self.requests: list[SourceSearchRequest] = []

    def search(self, request: SourceSearchRequest) -> SourceSearchPage:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        return SourceSearchPage(
            provider_id=self.page_provider_id or self.provider_id,
            contract_version=self.page_version or self.contract_version,
            hits=self.hits,
        )


def _error() -> ProviderExecutionError:
    return ProviderExecutionError(
        "secret transport detail",
        provider_id="flaky",
        error_code="transport_down",
        retryable=True,
    )


def test_input_requires_search_material() -> None:
    with pytest.raises(ValidationError):
        SourceDiscoveryInput(store_id=_STORE_ID)
    with pytest.raises(ValidationError):
        make_input(terms=("  ",))
    with pytest.raises(ValidationError):
        make_input(official_links=("",))


def test_input_budget_and_term_validation() -> None:
    assert make_input(budget=5).search_budget == 5
    assert make_input(budget=None).search_budget is None
    with pytest.raises(ValidationError):
        make_input(budget=0)
    with pytest.raises(ValidationError):
        make_input(budget=True)  # type: ignore[arg-type]


def test_planned_terms_are_deterministic() -> None:
    provider = _RecordingProvider()
    result = SourceDiscovery({provider.provider_id: provider}).execute(
        make_input(terms=("b", "a", "b", "c", "a"))
    )
    assert result.status is ExecutionStatus.SUCCESS
    assert provider.requests[0].terms == ("b", "a", "c")


def test_search_budget_limits_logical_scopes() -> None:
    one = _RecordingProvider(provider_id="p1", hits=())
    two = _RecordingProvider(provider_id="p2", hits=())
    three = _RecordingProvider(provider_id="p3", hits=())
    result = SourceDiscovery({"p1": one, "p2": two, "p3": three}).execute(
        make_input(terms=("x",), budget=2)
    )
    assert len(one.requests) == 1
    assert len(two.requests) == 1
    assert three.requests == []  # declared search budget exhausted before this scope
    assert any(i.error_code == "source.search_budget_exhausted" for i in result.issues)
    assert result.status is ExecutionStatus.PARTIAL


def test_new_input_fields_validation() -> None:
    source = SourceDiscoveryInput(
        store_id=_STORE_ID,
        store_name="가게",
        branch_name="지점",
        address="주소",
        source_types=("web",),
        authorized_terms=("x",),
    )
    assert source.store_name == "가게"
    assert source.branch_name == "지점"
    assert source.address == "주소"
    with pytest.raises(ValidationError):
        SourceDiscoveryInput(store_id=_STORE_ID, store_name=" x ")
    with pytest.raises(ValidationError):
        SourceCandidate(
            store_id=_STORE_ID, url="https://example.com", found_at=datetime(2026, 1, 1)
        )


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://example.com/a?b=c#d", None),
        ("http://example.com", None),
        ("https://example.com:8443/x/y", None),
        ("javascript:alert(1)", _UNSAFE),
        ("data:text/plain,hi", _UNSAFE),
        ("ftp://example.com/file", _UNSAFE),
        ("example.com/path", _UNSAFE),
        ("/relative/path", _UNSAFE),
        ("https://", _UNSAFE),
        ("https://user:pass@example.com", _UNSAFE),
        ("https://exa mple.com", _UNSAFE),
        ("https://example.com/\x00", _UNSAFE),
        ("http://localhost/x", _UNSAFE),
        ("http://localhost./x", _UNSAFE),
        ("http://127.0.0.1/", _UNSAFE),
        ("http://10.0.0.1/", _UNSAFE),
        ("http://172.16.5.4/", _UNSAFE),
        ("http://192.168.1.1/", _UNSAFE),
        ("http://169.254.169.254/latest", _UNSAFE),
        ("http://0.0.0.0/", _UNSAFE),
        ("http://[::1]/", _UNSAFE),
        ("http://[fc00::1]/", _UNSAFE),
        ("http://[fe80::1]/", _UNSAFE),
        ("http://host:99999/", _UNSAFE),
        ("http://host:notaport/", _UNSAFE),
        ("https://93.184.216.34/", None),
    ],
)
def test_url_safety_screen(url: str, expected: str | None) -> None:
    assert url_safety_issue(url) == expected


def test_url_safety_screen_non_string() -> None:
    assert url_safety_issue(None) == _UNSAFE  # type: ignore[arg-type]


def test_host_names_are_not_dns_resolved_here() -> None:
    # 순수 스크리닝은 이름 해석을 하지 않는다 — DNS/리디렉션/최종 접속 대상
    # 검사는 추후 SourceMonitor 전송 경계 명세 사항.
    assert url_safety_issue("http://internal-corp-example.com/") is None


def test_candidate_requires_review_gates() -> None:
    assert (
        candidate_requires_review(
            status=SourceIdentityStatus.VERIFIED,
            permission=CollectionPermissionStatus.ALLOWED,
            url_issue=None,
            collision=False,
        )
        is False
    )
    assert (
        candidate_requires_review(
            status=SourceIdentityStatus.REVIEW_REQUIRED,
            permission=CollectionPermissionStatus.ALLOWED,
            url_issue=None,
            collision=False,
        )
        is True
    )
    assert (
        candidate_requires_review(
            status=SourceIdentityStatus.VERIFIED,
            permission=CollectionPermissionStatus.UNKNOWN,
            url_issue=None,
            collision=False,
        )
        is True
    )
    assert (
        candidate_requires_review(
            status=SourceIdentityStatus.VERIFIED,
            permission=CollectionPermissionStatus.ALLOWED,
            url_issue=_UNSAFE,
            collision=False,
        )
        is True
    )
    assert (
        candidate_requires_review(
            status=SourceIdentityStatus.VERIFIED,
            permission=CollectionPermissionStatus.ALLOWED,
            url_issue=None,
            collision=True,
        )
        is True
    )


def test_success_candidates_and_defaults() -> None:
    provider = _RecordingProvider()
    result = SourceDiscovery({provider.provider_id: provider}).execute(make_input())
    provider = _RecordingProvider()
    result = SourceDiscovery({provider.provider_id: provider}).execute(make_input())
    assert result.status is ExecutionStatus.SUCCESS
    assert [c.url for c in result.candidates] == [
        "https://example.com/cafes/origin",
        "https://example.com/stores/branch-two",
    ]
    for candidate in result.candidates:
        assert candidate.store_id == _STORE_ID
        assert candidate.brand_id == _BRAND_ID
        assert candidate.searched_terms == ("origin",)
        assert candidate.discovered_by_provider_id == provider.provider_id
        assert candidate.channel_hint is None
        assert candidate.evidence == (SourceEvidenceKind.PROVIDER_SEARCH_HIT,)
        assert candidate.source_identity_status is SourceIdentityStatus.REVIEW_REQUIRED
        assert candidate.collection_permission is CollectionPermissionStatus.UNKNOWN
        assert candidate.requires_review is True
    assert [i.error_code for i in result.issues] == [
        _PERMISSION,
        _PERMISSION,
    ]
    assert provider.requests[0].terms == ("origin",)


def test_provider_channel_hint_is_recorded_but_not_used_as_verdict() -> None:
    hit = SourceSearchHit(
        url="https://example.com/blog",
        title="Official Blog",
        channel_hint="official_blog",
    )
    provider = _RecordingProvider(hits=(hit,))
    result = SourceDiscovery({provider.provider_id: provider}).execute(make_input())
    (candidate,) = result.candidates
    assert candidate.channel_hint == "official_blog"
    assert candidate.discovered_by_provider_id == provider.provider_id
    assert candidate.source_identity_status is SourceIdentityStatus.REVIEW_REQUIRED


def test_official_link_seed_is_candidate_not_verdict() -> None:
    provider = _RecordingProvider(hits=())
    result = SourceDiscovery({provider.provider_id: provider}).execute(
        make_input(terms=(), official_links=("https://example.com/about",))
    )
    assert result.status is ExecutionStatus.SUCCESS
    (candidate,) = result.candidates
    assert candidate.url == "https://example.com/about"
    assert candidate.evidence == (SourceEvidenceKind.EXISTING_OFFICIAL_LINK,)
    assert candidate.searched_terms == ()
    assert candidate.source_identity_status is SourceIdentityStatus.REVIEW_REQUIRED


def test_same_title_collision_flagged_not_merged() -> None:
    hits = (
        SourceSearchHit(url="https://example.com/a", title="Same Name"),
        SourceSearchHit(url="https://example.com/b", title="  same name  "),
    )
    provider = _RecordingProvider(hits=hits)
    result = SourceDiscovery({provider.provider_id: provider}).execute(make_input())
    assert len(result.candidates) == 2
    assert {c.url for c in result.candidates} == {
        "https://example.com/a",
        "https://example.com/b",
    }
    assert any(i.error_code == "source.name_collision" for i in result.issues)
    assert all(c.requires_review for c in result.candidates)
    assert all("source.name_collision" in c.review_flags for c in result.candidates)


def test_duplicate_url_flagged_not_merged() -> None:
    hit = SourceSearchHit(url="https://example.com/same", title="Same")
    provider = _RecordingProvider(hits=(hit, hit))
    result = SourceDiscovery({provider.provider_id: provider}).execute(make_input())
    # The provider returned the same URL twice: flagged, both kept, no merge.
    assert len(result.candidates) == 2
    assert any(i.error_code == "source.duplicate_url" for i in result.issues)
    assert all("source.duplicate_url" in c.review_flags for c in result.candidates)


def test_unsafe_url_flagged() -> None:
    provider = _RecordingProvider(hits=(SourceSearchHit(url="javascript:alert(1)"),))
    result = SourceDiscovery({provider.provider_id: provider}).execute(make_input())
    (candidate,) = result.candidates
    assert candidate.url_safety_issue == _UNSAFE
    assert candidate.requires_review is True
    assert any(i.error_code == _UNSAFE for i in result.issues)


def test_provider_error_partial_without_leaking_message() -> None:
    flaky = _RecordingProvider(provider_id="flaky", error=_error())
    healthy = SyntheticSourceSearchProvider(provider_id="healthy")
    report = SourceDiscovery({"flaky": flaky, "healthy": healthy})
    result = report.execute(make_input())
    assert result.status is ExecutionStatus.PARTIAL
    codes = [i.error_code for i in result.issues]
    assert "transport_down" in codes
    assert len(result.candidates) == 2
    # The transport message is a secret-bearing detail, never copied to issues.
    assert "secret transport detail" not in repr(result.issues)
    transport = next(i for i in result.issues if i.error_code == "transport_down")
    assert transport.fingerprint == "flaky:transport_down"
    assert transport.retryable is True


class _RaisingProvider:
    """Structural double that raises an unexpected (non-provider) error."""

    provider_id = "raising"
    contract_version = "1.0.0"

    def search(self, request: SourceSearchRequest) -> SourceSearchPage:
        raise RuntimeError("unexpected failure")


def test_unexpected_exception_does_not_escape_engine() -> None:
    healthy = SyntheticSourceSearchProvider(provider_id="healthy")
    flaky = _RaisingProvider()
    result = SourceDiscovery({"raising": flaky, "healthy": healthy}).execute(
        make_input(terms=("origin",))
    )
    assert result.status is ExecutionStatus.PARTIAL
    assert [c.url for c in result.candidates] == [
        "https://example.com/cafes/origin",
        "https://example.com/stores/branch-two",
    ]
    assert any(
        i.error_code == "source.provider_unexpected_error" for i in result.issues
    )
    assert not any("unexpected failure" in str(issue) for issue in result.issues)


def test_page_contract_violation_fails_scope() -> None:
    provider = _RecordingProvider(page_version="0.9.0")
    result = SourceDiscovery({provider.provider_id: provider}).execute(make_input())
    assert result.status is ExecutionStatus.FAILED
    assert any(i.error_code == "contract_version_mismatch" for i in result.issues)


def test_page_provider_id_mismatch() -> None:
    provider = _RecordingProvider(page_provider_id="someone-else")
    result = SourceDiscovery({provider.provider_id: provider}).execute(make_input())
    assert any(i.error_code == "provider_id_mismatch" for i in result.issues)


def test_registry_key_must_match_provider_id() -> None:
    provider = SyntheticSourceSearchProvider(provider_id="other")
    with pytest.raises(ValueError):
        SourceDiscovery({"synthetic-source": provider})


def test_no_providers_rejected() -> None:
    with pytest.raises(ValueError):
        SourceDiscovery({}).execute(make_input())


def test_hit_contract_validation() -> None:
    with pytest.raises(ValidationError):
        SourceSearchHit(url="")


def test_build_source_discovery_input_keeps_terms_authorized_only() -> None:
    view = StoreView(
        store_id=_STORE_ID,
        display_name="Origin Cafe",
        address="경기도 성남시 분당구",
        category="카페",
        latitude=37.5,
        longitude=127.1,
        distance_m=100.0,
        provider_stated_period="202609",
        dataset_identifier="15012005",
        branch_name="서현점",
        policy_id=None,
        source=None,
        batch_id="b",
        collected_at=None,
        provider_refs=(),
    )
    discovered = build_source_discovery_input(view)
    assert discovered is not None
    assert discovered.authorized_terms == ("Origin Cafe", "서현점")
    assert discovered.store_name == "Origin Cafe"
    assert discovered.branch_name == "서현점"
    assert discovered.address == "경기도 성남시 분당구"
    assert discovered.search_budget == 1
    assert discovered.store_id == _STORE_ID

    unnamed = replace(view, display_name=None, branch_name=None)
    assert build_source_discovery_input(unnamed) is None


class RecordingPermissionGate:
    def __init__(self, allowed: set[str]) -> None:
        self.allowed = allowed
        self.checks: list[str] = []

    def allows(self, provider_id: str) -> bool:
        self.checks.append(provider_id)
        return provider_id in self.allowed


def test_permission_gate_denies_before_any_provider_call() -> None:
    provider = _GateRecordingProvider()
    gate = RecordingPermissionGate(set())
    result = SourceDiscovery({provider.provider_id: provider}, gate).execute(make_input())
    assert result.status is ExecutionStatus.RESTRICTED
    assert [issue.error_code for issue in result.issues] == [SEARCH_PERMISSION_DENIED]
    assert result.candidates == []
    assert gate.checks == [provider.provider_id]
    assert provider.calls == 0


def test_permission_gate_partial_denial_is_NOT_SUCCESS() -> None:
    allowed = _GateRecordingProvider()
    denied = _GateRecordingProvider()
    denied.provider_id = "denied"
    gate = RecordingPermissionGate({allowed.provider_id})
    result = SourceDiscovery(
        {allowed.provider_id: allowed, denied.provider_id: denied},
        gate,
    ).execute(make_input())
    assert result.status is ExecutionStatus.PARTIAL
    assert allowed.calls == 1
    assert denied.calls == 0
    assert denied.provider_id in gate.checks


class _GateRecordingProvider:
    provider_id = "synthetic-source"
    contract_version = "1.0.0"

    def __init__(self) -> None:
        self.calls = 0

    def search(self, request: SourceSearchRequest) -> SourceSearchPage:
        self.calls += 1
        return SourceSearchPage(
            provider_id=self.provider_id,
            contract_version=self.contract_version,
            hits=SYNTHETIC_SOURCE_HITS,
        )

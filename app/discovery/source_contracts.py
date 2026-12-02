"""SourceDiscovery engine — contracts and provider interface.

Implements the SourceDiscovery surface of ``Docs/ENGINE_SPEC.md`` §4:

- input: store/brand internal id, permission-cleared name/address terms,
  existing official links, search budget;
- output: candidate URLs, officiality evidence and
  ``SourceIdentityStatus``, ``CollectionPermissionStatus``, review flag.

Deliberately out of scope here (separate approval/decision required):

- physical persistence of candidates — no approved DDL (DATA_MODEL.md §3);
- any real search provider (DECISIONS.md OPEN-005), network calls, crawling,
  OCR/LLM or paid services — the first implementation is DB-free and
  fixture/synthetic only;
- officiality verdicts: search ranking, name similarity and model confidence
  are not verdict evidence, so ``SourceIdentityStatus.VERIFIED`` is not
  produced here — a review/evidence step has to confirm it;
- identity merges: same-name (title) collisions are flagged for review,
  candidates are never merged and provider external ids stay opaque references;
- collection itself: ``SourceMonitor`` collects under an ``ALLOWED``
  permission verdict; this engine only carries the permission status and
  never assumes ``ALLOWED``.

Fixtures model policy states as test data — not claims about any real provider.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Protocol, runtime_checkable
from uuid import UUID, uuid4

from pydantic import Field, StrictInt, field_validator, model_validator

from app.contracts.enums import (
    CollectionPermissionStatus,
    ExecutionStatus,
    SourceIdentityStatus,
)
from app.contracts.envelope import ContractModel, ExecutionIssue

#: Synthetic-provider fixtures declare this contract version; the engine
#: checks pages against it (same rule as ``DEFAULT_PROVIDER_CONTRACT_VERSION``).
DEFAULT_SOURCE_CONTRACT_VERSION = "1.0.0"

#: Engine-side issue codes for the checks this first implementation can run.
SOURCE_PERMISSION_NOT_ALLOWED = "source.permission_not_allowed"
SOURCE_URL_UNSAFE = "source.url_unsafe"
SOURCE_NAME_COLLISION = "source.name_collision"
SOURCE_DUPLICATE_URL = "source.duplicate_url"
SEARCH_PERMISSION_DENIED = "source.search_permission_denied"


class SourceEvidenceKind(StrEnum):
    """Provenance of a candidate URL — explicitly not a verdict.

    An existing official link or a provider search hit records where the URL
    came from; neither is an officiality judgement.
    """

    EXISTING_OFFICIAL_LINK = "EXISTING_OFFICIAL_LINK"
    PROVIDER_SEARCH_HIT = "PROVIDER_SEARCH_HIT"


class SourceRef(ContractModel):
    """Provider-issued external reference; never an internal identifier."""

    provider_id: str = Field(min_length=1)
    external_id: str = Field(min_length=1)


class SourceDiscoveryInput(ContractModel):
    """Validated SourceDiscovery request (ENGINE_SPEC §4 input surface)."""

    store_id: UUID
    brand_id: UUID | None = None
    #: 상호·주소 등 — 사용 권한이 확보된 용어만 담는다 (입력 계약이 강제).
    authorized_terms: tuple[str, ...] = ()
    #: 기존 공식 링크(주어지면 후보 재료; 링크 존재 ≠ 공식 판정).
    official_links: tuple[str, ...] = ()
    #: 이름/지점명/주소 — 권한 확보된 입력 문맥에서 기록용(엔진이 생성·추론하지 않음).
    store_name: str | None = None
    branch_name: str | None = None
    address: str | None = None
    #: 허용 출처 유형 등 호출자 정의 어휘(엔진은 필터하지 않고 계보/계획에 보존).
    source_types: tuple[str, ...] = ()
    #: 검색 예산(선언·엔진 논리 예산 대상). 실제 호출 회계는 공급자 구현/예산
    #: 관리기가 담당한다 — 엔진이 HTTP 예산을 추측·대체하지 않는다
    #: (OPEN-005; PART B 규칙).
    search_budget: Annotated[StrictInt, Field(ge=1)] | None = None

    @field_validator(
        "store_name",
        "branch_name",
        "address",
        "source_types",
        "authorized_terms",
        "official_links",
    )
    @classmethod
    def _no_blank_values(cls, value):
        if value is None:
            return None
        if isinstance(value, str):
            if value != value.strip() or not value.strip():
                raise ValueError("must be a non-blank string without outer whitespace")
            return value
        if any(not item.strip() for item in value):
            raise ValueError("must not contain blank items")
        return value

    @model_validator(mode="after")
    def _require_search_material(self) -> SourceDiscoveryInput:
        if not (self.authorized_terms or self.official_links):
            raise ValueError("authorized_terms or official_links required for a search")
        return self


class SourceSearchRequest(ContractModel):
    """Internal request handed to a search provider (one logical search)."""

    terms: tuple[str, ...] = ()
    limit: Annotated[StrictInt, Field(ge=1)] | None = None


class SourceSearchHit(ContractModel):
    """One provider hit; URL is candidate material, not a verdict."""

    url: str = Field(min_length=1)
    title: str | None = None
    snippet: str | None = None
    #: Optional channel hint from the provider (homepage/blog/social/etc.).
    #: A hint is not a channel classification and never upgrades officiality.
    channel_hint: str | None = None


class SourceSearchPage(ContractModel):
    """One provider response. Pagination/cursor semantics stay provider-side."""

    provider_id: str = Field(min_length=1)
    contract_version: str = Field(min_length=1)
    hits: tuple[SourceSearchHit, ...] = ()


@runtime_checkable
class SourceSearchProvider(Protocol):
    """Structural search-provider contract.

    ``provider_id`` / ``contract_version`` / ``search`` mirror the place
    provider protocol; providers own their request budget and terms.
    """

    provider_id: str
    contract_version: str

    def search(self, request: SourceSearchRequest) -> SourceSearchPage:
        """Return the provider's hits for one logical search."""
        raise NotImplementedError


class SourceCandidate(ContractModel):
    """Discovery output: a candidate URL + provenance, not an entity record.

    No internal entity exists yet (no approved DDL), so identity stays
    candidate-scoped. ``source_identity_status`` defaults to
    ``REVIEW_REQUIRED`` and is never auto-upgraded from ranking/similarity/
    confidence.
    """

    candidate_id: UUID = Field(default_factory=uuid4)
    store_id: UUID
    brand_id: UUID | None = None
    url: str = Field(min_length=1)
    found_at: datetime | None = None  # 엔진/호출자가 기록한 발견 시각(관찰값)
    searched_terms: tuple[str, ...] = ()
    evidence: tuple[SourceEvidenceKind, ...] = ()
    #: 후보를 발견하게 한 공급자(검색 히트)와 그 공급자가 제공한 채널 단서.
    #: 후보의 공식성 판정과는 무관한 계보·검수 정보다.
    discovered_by_provider_id: str | None = None
    channel_hint: str | None = None
    #: 동일성 판단 근거(호출자/공급자 제공 어휘; 엔진이 판정·추론하지 않음)
    identity_basis: tuple[str, ...] = ()
    source_ref: SourceRef | None = None
    source_identity_status: SourceIdentityStatus = SourceIdentityStatus.REVIEW_REQUIRED
    collection_permission: CollectionPermissionStatus = (
        CollectionPermissionStatus.UNKNOWN
    )
    url_safety_issue: str | None = None
    #: 후보별 충돌/중복 상태(구조화; 병합 판단·판정 아님)
    review_flags: tuple[str, ...] = ()
    requires_review: bool = True

    @field_validator("identity_basis", "review_flags")
    @classmethod
    def _no_blank_items(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not item.strip() for item in value):
            raise ValueError("must not contain blank items")
        return value

    @field_validator("found_at")
    @classmethod
    def _found_at_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("found_at must be timezone-aware")
        return value


class SourceDiscoveryResult(ContractModel):
    """Engine output for one discovery run."""

    store_id: UUID
    brand_id: UUID | None = None
    status: ExecutionStatus
    candidates: list[SourceCandidate] = Field(default_factory=list)
    issues: list[ExecutionIssue] = Field(default_factory=list)

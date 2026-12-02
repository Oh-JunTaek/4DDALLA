"""StoreDiscovery engine package (P2-STORE-01, first implementation).

Exports the engine contracts, the swappable place-provider interface, the
synthetic fixture provider and the execution coordinator. See
``Docs/ENGINE_SPEC.md`` §3 for the contract surface and the package modules
for details.
"""

from .contracts import (
    CANDIDATE_DUPLICATE_STATUS_VALUES,
    CROSS_PROVIDER_DUPLICATE_KEY_UNDEFINED,
    CandidateDuplicateStatus,
    Coordinate,
    DataUseRights,
    EvidenceKind,
    ProviderPlace,
    ProviderPlaceRef,
    ProviderSearchPage,
    ProviderSearchRequest,
    StoreCandidate,
    StoreDiscoveryInput,
    StoreDiscoveryResult,
)
from .coordinator import DATA_USE_UNCONFIRMED_ISSUE_CODE, StoreDiscovery
from .http_budget import (
    BUDGET_EXHAUSTED,
    BUDGET_NOT_CONFIGURED,
    POC_BUDGET_PARAMS,
    HttpBudget,
)
from .providers import (
    DEFAULT_PROVIDER_CONTRACT_VERSION,
    SYNTHETIC_PLACES,
    PlaceSearchProvider,
    ProviderExecutionError,
    SyntheticPlaceProvider,
    haversine_meters,
)
from .semas_provider import (
    DATASET_ID,
    SEMAS_BASE_ENDPOINT,
    SEMAS_OPERATION,
    SEMAS_PROVIDER_ID,
    SEMAS_SERVICE_KEY_ENV,
    SemasPlaceProvider,
)
from .source_contracts import (
    DEFAULT_SOURCE_CONTRACT_VERSION,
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
from .source_discovery import (
    SYNTHETIC_SOURCE_HITS,
    SourceDiscovery,
    SyntheticSourceSearchProvider,
    candidate_requires_review,
    url_safety_issue,
)
from .source_link import build_source_discovery_input

__all__ = [
    "BUDGET_EXHAUSTED",
    "BUDGET_NOT_CONFIGURED",
    "CANDIDATE_DUPLICATE_STATUS_VALUES",
    "CROSS_PROVIDER_DUPLICATE_KEY_UNDEFINED",
    "DATASET_ID",
    "DATA_USE_UNCONFIRMED_ISSUE_CODE",
    "DEFAULT_PROVIDER_CONTRACT_VERSION",
    "DEFAULT_SOURCE_CONTRACT_VERSION",
    "POC_BUDGET_PARAMS",
    "SEMAS_BASE_ENDPOINT",
    "SEMAS_OPERATION",
    "SEMAS_PROVIDER_ID",
    "SEMAS_SERVICE_KEY_ENV",
    "SOURCE_DUPLICATE_URL",
    "SOURCE_NAME_COLLISION",
    "SOURCE_PERMISSION_NOT_ALLOWED",
    "SOURCE_URL_UNSAFE",
    "SYNTHETIC_PLACES",
    "SYNTHETIC_SOURCE_HITS",
    "CandidateDuplicateStatus",
    "Coordinate",
    "DataUseRights",
    "EvidenceKind",
    "HttpBudget",
    "PlaceSearchProvider",
    "ProviderExecutionError",
    "ProviderPlace",
    "ProviderPlaceRef",
    "ProviderSearchPage",
    "ProviderSearchRequest",
    "SemasPlaceProvider",
    "SourceCandidate",
    "SourceDiscovery",
    "SourceDiscoveryInput",
    "SourceDiscoveryResult",
    "SourceEvidenceKind",
    "SourceSearchHit",
    "SourceSearchPage",
    "SourceSearchProvider",
    "SourceSearchRequest",
    "StoreCandidate",
    "StoreDiscovery",
    "StoreDiscoveryInput",
    "StoreDiscoveryResult",
    "SyntheticPlaceProvider",
    "SyntheticSourceSearchProvider",
    "build_source_discovery_input",
    "candidate_requires_review",
    "haversine_meters",
    "url_safety_issue",
]

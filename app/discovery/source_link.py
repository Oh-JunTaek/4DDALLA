"""Bridge stored discovery output to the SourceDiscovery input contract.

``StoreView`` carries the rights-checked display projection; it is not itself a
source-search request. This module provides a deterministic, opt-in mapping for
callers that already hold permission to use the stored terms for source search.
It does not publish or crawl anything and does not turn a store row into a source
identity.
"""

from __future__ import annotations

from app.discovery.source_contracts import SourceDiscoveryInput
from app.storage.read import StoreView


def build_source_discovery_input(view: StoreView) -> SourceDiscoveryInput | None:
    """Build one source search from a stored, display-authorized place.

    Returns ``None`` when no usable name-like term exists. The returned input
    uses only the stored display name/branch name; the address is carried as
    context, not silently added as search material beyond the term choices
    here. ``search_budget`` is one logical provider scope.
    """
    terms: list[str] = []
    for value in (view.display_name, view.branch_name):
        if isinstance(value, str) and value.strip():
            candidate = value.strip()
            if candidate not in terms:
                terms.append(candidate)
    if not terms:
        return None
    return SourceDiscoveryInput(
        store_id=view.store_id,
        authorized_terms=tuple(terms),
        store_name=view.display_name,
        branch_name=view.branch_name,
        address=view.address,
        search_budget=1,
    )

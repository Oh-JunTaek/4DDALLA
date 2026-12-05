"""Local, read-only brand candidate exploration for early discovery work.

The tool deliberately does not write to the database. It groups already
registered stores by normalized name tokens and reports only aggregate counts
by default. Detailed rows can be to review locally only when the operator
explicitly requests an output file.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from geoalchemy2 import Geography
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db.models import PlaceObservation, ProviderPlaceRef, Store, StoreAlias
from app.discovery.service_scope import is_service_target, service_category

# Deliberately conservative candidates for service-oriented store regions.  A
# store can have free-form categories; the tool leaves an unclear category out
# of the service cohort instead of guessing.
SERVICE_KEYWORDS = (
    "restaurant",
    "food",
    "kitchen",
    "cuisine",
    "cafe",
    "coffee",
    "bakery",
    "dessert",
    "brunch",
)


@dataclass(frozen=True, slots=True)
class StoreCandidateRow:
    """Aggregate-safe candidate data; no canonical names are exposed."""

    store_id: str
    name: str
    normalized_tokens: tuple[str, ...]
    brand_ids: tuple[str, ...]
    in_radius: bool
    service_category: str | None


@dataclass(frozen=True, slots=True)
class CandidateGroup:
    """One group of stores sharing a normalized brand token."""

    token: str
    store_ids: tuple[str, ...]
    backend_store_ids: tuple[str, ...]
    counts: int
    candidates: tuple[StoreCandidateRow, ...]
    ambiguous: bool


def _strip_title(numbered: str) -> str:
    return re.sub(r"\s*#?\s*\d+\s*$", "", numbered).strip()


def normalize_store_name(raw_name: str) -> list[str]:
    """Normalize a store label into lowercase tokens while retaining Korean.

    Whitespace is normalized, punctuation becomes separators, and numeric
    suffixes are removed. The returned list is stable and contains no synthetic
    or inferred brand information.
    """
    if not isinstance(raw_name, str):
        raise TypeError("store name must be a string")
    normalized = unicodedata.normalize("NFKC", raw_name).casefold()
    token_text = re.sub(r"[^0-9a-z가-힣]+", " ", normalized)
    tokens = [token for token in token_text.split() if token]
    while tokens and tokens[-1].isdigit():
        tokens.pop()
    return tokens


def _geography_point(longitude: Any, latitude: Any) -> Any:
    geo_point = Geography(geometry_type="Point", srid=4326)
    return func.ST_SetSRID(func.ST_Point(longitude, latitude), 4326).cast(geo_point)


def _candidate_tokens(candidate: Mapping[str, Any]) -> tuple[str, ...]:
    raw_tokens = candidate.get("normalized_name", ())
    if isinstance(raw_tokens, str):
        raw_tokens = (raw_tokens,)
    return tuple(
        str(token).strip().casefold()
        for token in raw_tokens
        if isinstance(token, str) and token.strip()
    )


def _candidate_label(candidate: Mapping[str, Any], tokens: tuple[str, ...]) -> str:
    raw_label = candidate.get("brand_guess")
    if isinstance(raw_label, str) and raw_label.strip():
        return raw_label.strip()
    return tokens[0] if tokens else ""


def _candidate_store_ids(candidate: Mapping[str, Any]) -> tuple[Any, ...]:
    raw_store_ids = candidate.get("store_ids", ())
    if raw_store_ids is None:
        return ()
    if isinstance(raw_store_ids, (str, bytes, int)):
        raw_store_ids = (raw_store_ids,)
    return tuple(raw_store_ids)


def _candidate_score(candidate: Mapping[str, Any]) -> float:
    try:
        return float(candidate.get("score", 0.0))
    except (TypeError, ValueError):
        return 0.0


def _has_similar_branch_suffix(left: tuple[str, ...], right: tuple[str, ...]) -> bool:
    """Return whether two branch suffixes plausibly name the same location."""
    for left_token in left:
        for right_token in right:
            if left_token == right_token:
                return True
            shorter = min(len(left_token), len(right_token))
            if shorter < 2:
                continue
            common = 0
            for left_char, right_char in zip(left_token, right_token):
                if left_char != right_char:
                    break
                common += 1
            if common >= 2:
                return True
    return False


def rank_brand_candidates(
    candidates: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Aggregate candidate clues without treating any one clue as canonical.

    Candidates are already candidate observations; this helper only groups
    compatible observations for one operator review. A single candidate needs a
    separate review because it cannot establish that more than one store shares
    a brand.
    """
    entries: list[dict[str, Any]] = []
    for candidate in candidates:
        if not isinstance(candidate, Mapping):
            continue
        tokens = _candidate_tokens(candidate)
        if not tokens:
            continue
        entries.append(
            {
                "canonical_brand": _candidate_label(candidate, tokens),
                "tokens": tokens,
                "store_ids": _candidate_store_ids(candidate),
                "score": _candidate_score(candidate),
                "input": candidate,
            }
        )

    grouped: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        grouped.setdefault(entry["canonical_brand"], []).append(entry)

    ranked: list[dict[str, Any]] = []
    for label, members in grouped.items():
        members = sorted(members, key=lambda item: item["score"], reverse=True)
        clusters: list[list[dict[str, Any]]] = []
        for member in members:
            branch_tokens = member["tokens"][1:]
            for cluster in clusters:
                if any(
                    _has_similar_branch_suffix(branch_tokens, other["tokens"][1:])
                    for other in cluster
                ):
                    cluster.append(member)
                    break
            else:
                clusters.append([member])

        if not clusters:
            continue
        if len(clusters) > 1:
            # Prefer the cluster with the most distinct branch signatures; do
            # not glue unrelated branches merely because they share a token.
            clusters.sort(
                key=lambda cluster: (
                    len({other["tokens"][1:] for other in cluster}),
                    len(cluster),
                ),
                reverse=True,
            )
        selected = clusters[0]

        candidate_ids: list[Any] = []
        for member in selected:
            candidate_ids.extend(member["store_ids"])
        store_ids: list[Any] = []
        for store_id in candidate_ids:
            if store_id not in store_ids:
                store_ids.append(store_id)
        deferred_store_ids: list[Any] = []
        for other_cluster in clusters[1:]:
            for member in other_cluster:
                deferred_store_ids.extend(member["store_ids"])

        merged = {
            "canonical_brand": label,
            "normalized_name": list(selected[0]["tokens"]),
            "store_ids": store_ids,
            "candidate_ids": candidate_ids,
            "store_count": len(store_ids),
            "score": round(
                sum(member["score"] for member in selected), 6
            ),
            "conflict": any(
                bool(member["input"].get("conflict", False))
                for member in selected
            ),
            "ambiguous": any(
                bool(member["input"].get("ambiguous", False))
                or member["input"].get("needs_operator_confirmation", False)
                for member in selected
            ),
            "needs_operator_review": len(selected) < 2
            or any(member["input"].get("needs_operator_review", False) for member in selected),
            "source_count": len(selected),
        }
        if deferred_store_ids:
            merged["deferred_store_ids"] = deferred_store_ids
        ranked.append(merged)

    markers: dict[int, list[str]] = {}
    for item in ranked:
        branch_tokens = tuple(item["normalized_name"][1:])
        for other in ranked:
            if other is item:
                continue
            if other["canonical_brand"] == item["canonical_brand"]:
                continue
            other_tokens = other["normalized_name"][1:]
            if _has_similar_branch_suffix(branch_tokens, other_tokens):
                markers.setdefault(id(item), []).append(other["canonical_brand"])
    for item in ranked:
        sources = markers.get(id(item), [])
        item["merge_candidates"] = list(dict.fromkeys(sources))
    return ranked


@dataclass(frozen=True, slots=True)
class BrandDictionaryEntry:
    """Operator-reviewed brand vocabulary; this is not proof of ownership."""

    brand_name: str
    aliases: tuple[str, ...] = ()
    service_categories: tuple[str, ...] = ()
    verification_status: str = "UNVERIFIED"
    verification_note: str | None = None


@dataclass(frozen=True, slots=True)
class BrandDictionaryMatch:
    """One exact dictionary match for one store and one brand."""

    store_id: str
    store_name: str
    brand_name: str
    matched_alias: str
    match_basis: str = "unknown"


@dataclass(frozen=True, slots=True)

class StoreBrandDictionaryMatch:
    """All distinct brand matches found for one store."""

    store_id: str
    store_name: str
    matches: tuple[BrandDictionaryMatch, ...]
    needs_operator_review: bool


def _normalize_dictionary_text(raw_name: str) -> tuple[str, ...]:
    normalized = unicodedata.normalize("NFKC", str(raw_name)).casefold()
    token_text = re.sub(r"[^0-9a-z가-힣]+", " ", normalized)
    return tuple(token for token in token_text.split() if token)


def _name_variants(raw_name: str) -> tuple[set[tuple[str, ...]], set[str]]:
    tokens = normalize_store_name(raw_name)
    token_windows: set[tuple[str, ...]] = set()
    compact_variants: set[str] = set()
    for start in range(len(tokens)):
        for end in range(start + 1, len(tokens) + 1):
            window = tuple(tokens[start:end])
            token_windows.add(window)
            compact_variants.add("".join(window))
    return token_windows, compact_variants


def _coerce_brand_dictionary_entry(entry: Any) -> BrandDictionaryEntry | None:
    if isinstance(entry, BrandDictionaryEntry):
        name = entry.brand_name
        aliases = entry.aliases
        service_categories = entry.service_categories
        verification_status = entry.verification_status
        verification_note = entry.verification_note
    elif isinstance(entry, str):
        name = entry
        aliases = ()
        service_categories = ()
        verification_status = "UNVERIFIED"
        verification_note = None
    elif isinstance(entry, Mapping):
        name = (
            entry.get("brand_name")
            or entry.get("canonical_brand")
            or entry.get("canonical_name")
            or entry.get("name")
        )
        aliases = entry.get("aliases") or entry.get("alias_names") or ()
        service_categories = tuple(
            entry.get("service_categories") or entry.get("categories") or ()
        )
        verification_status = str(
            entry.get("verification_status") or entry.get("official_status") or "UNVERIFIED"
        )
        verification_note = entry.get("verification_note") or entry.get("note")
    else:
        return None

    if name is None or not str(name).strip():
        return None
    if isinstance(aliases, str):
        aliases = (aliases,)
    return BrandDictionaryEntry(
        brand_name=str(name).strip(),
        aliases=tuple(
            str(alias).strip()
            for alias in aliases
            if str(alias).strip() and str(alias).strip().casefold() != str(name).strip().casefold()
        ),
        service_categories=tuple(
            str(category).strip() for category in service_categories if str(category).strip()
        ),
        verification_status=str(verification_status or "UNVERIFIED").strip(),
        verification_note=verification_note,
    )


def find_brand_dictionary_matches(
    stores: Sequence[Mapping[str, Any]],
    brand_dictionary: Sequence[Any],
) -> list[StoreBrandDictionaryMatch]:
    """Match store names against an explicit operator-supplied dictionary.

    Matching is exact at the normalized token or compact-text level. A mere
    character substring is not accepted, so an alias such as ``카페`` does not
    silently match ``카페루나``. Results are candidates for review only; the
    function never merges stores or asserts a brand id.
    """
    brand_entries: list[BrandDictionaryEntry] = []
    seen_brand_names: set[str] = set()
    for raw_entry in brand_dictionary:
        entry = _coerce_brand_dictionary_entry(raw_entry)
        if entry is None:
            raise ValueError("brand dictionary contains an invalid entry")
        key = entry.brand_name.casefold()
        if key in seen_brand_names:
            continue
        seen_brand_names.add(key)
        brand_entries.append(entry)

    results: list[StoreBrandDictionaryMatch] = []
    for store in stores:
        if not isinstance(store, Mapping):
            continue
        store_id_value = store.get("store_id", store.get("id"))
        if store_id_value is None:
            continue
        store_name_value = (
            store.get("display_name")
            or store.get("name")
            or store.get("canonical_name")
        )
        if store_name_value is None or not str(store_name_value).strip():
            continue
        store_name = str(store_name_value).strip()
        token_windows, compact_variants = _name_variants(store_name)

        matched_by_brand: dict[str, tuple[str, str, str]] = {}
        for brand in brand_entries:
            names = (brand.brand_name, *brand.aliases)
            for alias in names:
                alias_tokens = _normalize_dictionary_text(alias)
                if not alias_tokens:
                    continue
                alias_compact = "".join(alias_tokens)
                if alias_tokens in token_windows:
                    basis = "token"
                elif alias_compact in compact_variants:
                    basis = "compact"
                else:
                    continue
                matched_by_brand.setdefault(
                    brand.brand_name.casefold(),
                    (brand.brand_name, str(alias).strip(), basis),
                )

        if not matched_by_brand:
            continue
        matches = tuple(
            BrandDictionaryMatch(
                store_id=str(store_id_value),
                store_name=store_name,
                brand_name=brand_name,
                matched_alias=matched_alias,
                match_basis=match_basis,
            )
            for _, (brand_name, matched_alias, match_basis) in sorted(
                matched_by_brand.items(), key=lambda item: item[0]
            )
        )
        results.append(
            StoreBrandDictionaryMatch(
                store_id=str(store_id_value),
                store_name=store_name,
                matches=matches,
                needs_operator_review=len(matches) > 1,
            )
        )
    return results


def merge_brand_profiles(
    existing: Mapping[str, Any],
    candidate: Mapping[str, Any],
) -> dict[str, Any]:
    """Merge an existing profile with a candidate without selecting a winner.

    Aliases are retained as observations. A branch-like alias or a candidate
    explicitly marked ambiguous remains an operator-review signal; it is not
    silently promoted to the canonical brand.
    """
    merged = dict(existing)
    aliases: list[Any] = []
    for source in (existing.get("aliases", ()), candidate.get("aliases", ())):
        if isinstance(source, str):
            source = (source,)
        for alias in source:
            if alias not in aliases:
                aliases.append(alias)
    merged["aliases"] = aliases
    existing_name = existing.get("canonical_brand")
    candidate_name = candidate.get("canonical_brand")
    if existing_name:
        merged["canonical_brand"] = existing_name
    elif candidate_name:
        merged["canonical_brand"] = candidate_name
    elif "canonical_brand" not in merged:
        merged["canonical_brand"] = existing.get("canonical_brand", "")
    if (
        existing_name
        and candidate_name
        and str(existing_name).strip().casefold()
        != str(candidate_name).strip().casefold()
    ):
        merged["conflict"] = True

    candidate_conflict = bool(
        candidate.get("conflict", False) or candidate.get("ambiguous", False)
    )
    name_conflict = bool(merged.get("conflict", False))
    merged["conflict"] = bool(existing.get("conflict", False) or candidate_conflict or name_conflict)
    merged["ambiguous"] = bool(existing.get("ambiguous", False) or candidate.get("ambiguous", False))
    return merged


def _field(row: Mapping[str, Any], name: str) -> Any:
    if name in row:
        return row[name]
    return getattr(row, name, None)


class BrandCandidateExplorer:
    """Read-only aggregator over stores, brands, and store_aliases."""

    def __init__(self, session: Session, *, allow_service_refinement: bool = True) -> None:
        self._session = session
        self._allow_service_refinement = allow_service_refinement

    def load_stores(self) -> list[Store]:
        statement = select(Store)
        if self._allow_service_refinement:
            # SQLAlchemy does not expose a portable LIKE-any operator; use OR
            # explicitly so categories are never silently dropped.
            category_filter = [
                func.lower(Store.category).like(f"%{keyword}%") for keyword in SERVICE_KEYWORDS
            ]
            statement = statement.where(or_(*category_filter))
        return list(self._session.scalars(statement))

    def build_candidates(self) -> tuple[list[CandidateGroup], list[StoreCandidateRow]]:
        stores = self.load_stores()
        fetched_alias_rows = self._session.scalars(
            select(StoreAlias)
        ).all()
        aliases_by_store: dict[Any, list[str]] = {}
        for alias in fetched_alias_rows:
            if alias.store_id is None:
                continue
            aliases_by_store.setdefault(alias.store_id, []).append(alias.alias)

        all_rows: list[StoreCandidateRow] = []
        token_to_indices: dict[str, list[int]] = {}

        for store in stores:
            name_tokens = normalize_store_name(store.canonical_name or "")
            alias_tokens = [
                token
                for alias_text in aliases_by_store.get(store.id, [])
                for token in normalize_store_name(alias_text)
            ]
            all_tokens = tuple(name_tokens + alias_tokens)
            row = StoreCandidateRow(
                store_id=str(store.id),
                name=store.canonical_name or "",
                normalized_tokens=all_tokens,
                brand_ids=(),
                in_radius=False,
                service_category=store.category,
            )
            all_rows.append(row)
            for token in name_tokens:
                token_to_indices.setdefault(token, []).append(len(all_rows) - 1)

        groups: dict[str, list[int]] = {}
        for token, indices in token_to_indices.items():
            lowered = token.casefold()
            if lowered in {"by"}:
                continue
            groups[token] = indices

        returned_groups: list[CandidateGroup] = []
        for token, indices in sorted(groups.items(), key=lambda item: item[0].casefold()):
            selected_indices = self._deduplicate_store_indices(token, indices, all_rows)
            if len(selected_indices) < 2:
                continue
            candidate_store_ids = tuple(sorted({all_rows[index].store_id for index in selected_indices}))
            if len(candidate_store_ids) < 2:
                continue
            candidate_rows = tuple(all_rows[index] for index in selected_indices)
            returned_groups.append(
                CandidateGroup(
                    token=token,
                    store_ids=candidate_store_ids,
                    backend_store_ids=candidate_store_ids,
                    counts=len(candidate_store_ids),
                    candidates=candidate_rows,
                    ambiguous=self._tokens_overlap(candidate_rows),
                )
            )
        return returned_groups, all_rows

    def load_observation_candidates(
        self,
        latitude: float,
        longitude: float,
        radius_m: int,
        *,
        service_only: bool = False,
    ) -> tuple[list[CandidateGroup], list[StoreCandidateRow]]:
        """Build candidates from observation names within one geographic radius.

        Store rows in this schema do not carry display names; the viewable name
        lives in the provider observation. This method keeps one latest
        observation per store and applies the same token-grouping rules as
        ``build_candidates`` without changing the latter's read-only contract.
        """
        if not (isinstance(radius_m, int) and radius_m > 0):
            raise ValueError("radius_m must be a positive integer")
        if not (-90.0 <= latitude <= 90.0 and -180.0 <= longitude <= 180.0):
            raise ValueError("center coordinates are out of range")

        observation_geometry = _geography_point(
            PlaceObservation.longitude, PlaceObservation.latitude
        )
        center_geometry = _geography_point(longitude, latitude)
        statement = (
            select(
                Store.id,
                PlaceObservation.display_name,
                PlaceObservation.category_large,
                PlaceObservation.category_mid,
                PlaceObservation.category_small,
            )
            .join(ProviderPlaceRef, Store.id == ProviderPlaceRef.store_id)
            .join(PlaceObservation, PlaceObservation.ref_id == ProviderPlaceRef.id)
            .where(
                func.ST_DWithin(observation_geometry, center_geometry, radius_m)
            )
            .order_by(Store.id, PlaceObservation.collected_at.desc(), PlaceObservation.id.desc())
        )

        all_rows: list[StoreCandidateRow] = []
        seen_stores: set[object] = set()
        for store_id, display_name, category_large, category_mid, category_small in self._session.execute(statement):
            if store_id in seen_stores:
                continue
            if service_only and not is_service_target(
                category_large=category_large,
                category_mid=category_mid,
                category_small=category_small,
            ):
                continue
            text = (display_name or "").strip()
            all_rows.append(
                StoreCandidateRow(
                    store_id=str(store_id),
                    name=text,
                    normalized_tokens=tuple(normalize_store_name(text)),
                    brand_ids=(),
                    in_radius=True,
                    service_category=service_category(
                        category_large=category_large,
                        category_mid=category_mid,
                        category_small=category_small,
                    ),
                )
            )
            seen_stores.add(store_id)

        token_to_indices: dict[str, list[int]] = {}
        for index, row in enumerate(all_rows):
            for token in row.normalized_tokens:
                token_to_indices.setdefault(token, []).append(index)

        groups: dict[str, list[int]] = {
            token: indices
            for token, indices in token_to_indices.items()
            if token.casefold() not in {"by"}
        }

        returned_groups: list[CandidateGroup] = []
        for token, indices in sorted(groups.items(), key=lambda item: item[0].casefold()):
            selected_indices = self._deduplicate_store_indices(token, indices, all_rows)
            if len(selected_indices) < 2:
                continue
            candidate_store_ids = tuple(
                sorted({all_rows[index].store_id for index in selected_indices})
            )
            if len(candidate_store_ids) < 2:
                continue
            candidate_rows = tuple(all_rows[index] for index in selected_indices)
            returned_groups.append(
                CandidateGroup(
                    token=token,
                    store_ids=candidate_store_ids,
                    backend_store_ids=tuple(sorted(candidate_store_ids)),
                    counts=len(candidate_store_ids),
                    candidates=candidate_rows,
                    ambiguous=self._tokens_overlap(candidate_rows),
                )
            )
        return returned_groups, all_rows

    def _deduplicate_store_indices(
        self,
        token: str,
        indices: Sequence[int],
        rows: Sequence[StoreCandidateRow],
    ) -> list[int]:
        """Return one row per store that actually contains this token."""
        selected: list[int] = []
        seen: set[str] = set()
        needle = token.casefold()
        for index in indices:
            row = rows[index]
            if row.store_id in seen:
                continue
            if needle not in {value.casefold() for value in row.normalized_tokens}:
                continue
            selected.append(index)
            seen.add(row.store_id)
        return selected

    def _tokens_overlap(self, rows: Sequence[StoreCandidateRow]) -> bool:
        sets = [set(row.normalized_tokens) for row in rows]
        for i, left in enumerate(sets):
            for right in sets[i + 1 :]:
                if left.intersection(right):
                    return True
        return False

    def _estimate_confidence(self, token: str, rows: Sequence[StoreCandidateRow]) -> float:
        tokencount = len(token)
        baseline = 0.35
        if tokencount >= 6:
            baseline += 0.18
        if tokencount >= 9:
            baseline += 0.10
        distinct = len({row.normalized_tokens for row in rows})
        return min(0.75, baseline + distinct * 0.06)

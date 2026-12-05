"""Read-only review parsing and store-link planning."""

from __future__ import annotations

import csv
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from app.db.models import Brand, Store

DECISION_APPROVED = "APPROVED"
DECISION_PENDING = "PENDING"
DECISION_ON_HOLD = "ON_HOLD"
DECISION_REJECTED = "REJECTED"
DECISION_VALUES = (
    DECISION_APPROVED,
    DECISION_PENDING,
    DECISION_ON_HOLD,
    DECISION_REJECTED,
)
VALID_DECISION_VALUES = frozenset(DECISION_VALUES)


@dataclass(frozen=True, slots=True)
class ReviewEntry:
    """One parsed row from an operator review CSV."""

    store_id: str
    brand_name: str
    decision: str
    evidence: str
    matched_alias: str
    row_number: int


@dataclass(frozen=True, slots=True)
class StoreLinkState:
    """Existing brand connection information read from the database."""

    store_id: str
    brand_id: str | None = None
    brand_name: str | None = None
    source_brand_names: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class LinkPlanEntry:
    """One outcome of pairing a review row with store data."""

    store_id: str
    brand_name: str
    decision: str
    evidence: str
    matched_alias: str
    row_number: int
    store_found: bool
    existing_brand_id: str | None
    existing_brand_name: str | None
    action: str
    reason: str


@dataclass(frozen=True, slots=True)
class LinkPlanSummary:
    """Aggregate counts for reporting without exposing row-level values."""

    total_rows: int
    approved: int
    plannable_approved: int
    pending: int
    on_hold: int
    rejected: int
    unrecognized: int
    blocked_approved: int
    missing_evidence: int
    missing_store: int
    existing_linked_rows: int
    conflicting_stores: int


@dataclass(frozen=True, slots=True)
class LinkPlan:
    entries: tuple[LinkPlanEntry, ...]
    summary: LinkPlanSummary


_PICK_KEYS = (
    ("store_identifier", "store_id", "id"),
    ("brand_name", "brand", "canonical_brand"),
    ("review_decision", "decision", "official_decision", "review_status"),
    ("official_evidence", "evidence", "verification_evidence", "evidence_url"),
    ("matched_alias", "alias"),
)


def _pick(row: Mapping[str, str], keys: tuple[str, ...]) -> str:
    for key in keys:
        value = row.get(key)
        if value is None:
            continue
        cleaned = value.strip()
        if cleaned:
            return cleaned
    return ""


def _normalize_decision(raw: str) -> str:
    return raw.strip().upper()


def parse_review_csv(path: Any) -> list[ReviewEntry]:
    """Parse an operator-edited review CSV without validating or applying it."""

    with open(path, encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            return []
        entries: list[ReviewEntry] = []
        for row in reader:
            store_id = _pick(row, _PICK_KEYS[0])
            brand_name = _pick(row, _PICK_KEYS[1])
            if not store_id or not brand_name:
                continue
            entries.append(
                ReviewEntry(
                    store_id=store_id,
                    brand_name=brand_name,
                    decision=_normalize_decision(_pick(row, _PICK_KEYS[2])),
                    evidence=_pick(row, _PICK_KEYS[3]),
                    matched_alias=_pick(row, _PICK_KEYS[4]),
                    row_number=reader.line_num,
                )
            )
    return entries


def _existing_names(linkage: Any) -> tuple[str | None, tuple[str, ...]]:
    if isinstance(linkage, StoreLinkState):
        label = linkage.brand_name or linkage.brand_id
        return (str(label) if label else None), tuple(linkage.source_brand_names)
    if isinstance(linkage, str):
        return linkage or None, ()
    if isinstance(linkage, Mapping):
        label = linkage.get("brand_name") or linkage.get("brand_id")
        return (
            str(label) if label else None,
            tuple(
                str(name)
                for name in linkage.get("source_brand_names", ())
                if str(name).strip()
            ),
        )
    return None, ()


def build_link_plan(
    decisions: Sequence[ReviewEntry],
    *,
    store_ids: set[str] | None = None,
    existing_links: Mapping[str, Any] | None = None,
) -> LinkPlan:
    """Return a deterministic read-only plan from review rows."""
    existing_links = existing_links or {}
    approved_brands: dict[str, set[str]] = {}
    for row in decisions:
        if row.decision == DECISION_APPROVED:
            approved_brands.setdefault(row.store_id, set()).add(
                row.brand_name.casefold()
            )
    conflicts = {
        store_id
        for store_id, brands in approved_brands.items()
        if len(brands) > 1
    }
    entries: list[LinkPlanEntry] = []
    pending = on_hold = rejected = unrecognized = 0
    approved_count = 0
    plannable = 0
    blocked = 0
    missing_evidence = 0
    missing_store = 0
    existing_rows = 0

    for row in decisions:
        linkage = existing_links.get(row.store_id)
        names = _existing_names(linkage)
        existing_name, source_names = names
        if isinstance(linkage, StoreLinkState):
            existing_brand_id = linkage.brand_id
        elif isinstance(linkage, Mapping):
            existing_brand_id = linkage.get("brand_id")
        else:
            existing_brand_id = None
        existing_names = tuple(
            dict.fromkeys([existing_name, *source_names] if existing_name else source_names)
        )
        linked = bool(existing_names)
        store_found = True if store_ids is None else row.store_id in store_ids
        reasons: list[str] = []
        if row.decision not in VALID_DECISION_VALUES:
            reasons.append("unrecognized decision")
        if row.decision == DECISION_APPROVED:
            if not row.evidence:
                reasons.append("approval requires official evidence")
            if not store_found:
                reasons.append("store not found")
            if row.store_id in conflicts:
                reasons.append("multiple approved brands for this store")

        action = "NO_LINK_CHANGE"
        reason = ""
        if row.decision == DECISION_APPROVED and not reasons:
            if linked:
                existing_rows += 1
                if row.brand_name.casefold() in {
                    name.casefold() for name in existing_names
                }:
                    action = "ALREADY_LINKED"
                    reason = "store already linked to this brand"
                else:
                    action = "PRESERVE_EXISTING_BRAND"
                    reason = "existing brand connection preserved; no overwrite"
            else:
                plannable += 1
                action = "PROPOSE_LINK"
                reason = "ready for a separate authorized application"
        elif row.decision == DECISION_APPROVED:
            blocked += 1
            action = "BLOCKED"
            reason = " / ".join(reasons)
            if not row.evidence:
                missing_evidence += 1
            if not store_found:
                missing_store += 1
        elif row.decision not in VALID_DECISION_VALUES:
            unrecognized += 1
            action = "BLOCKED"
            reason = " / ".join(reasons) or "unrecognized decision"
        else:
            reason = "no approval requested"

        if row.decision == DECISION_APPROVED:
            approved_count += 1
        elif row.decision == DECISION_PENDING:
            pending += 1
        elif row.decision == DECISION_ON_HOLD:
            on_hold += 1
        elif row.decision == DECISION_REJECTED:
            rejected += 1
        entries.append(
            LinkPlanEntry(
                store_id=row.store_id,
                brand_name=row.brand_name,
                decision=row.decision,
                evidence=row.evidence,
                matched_alias=row.matched_alias,
                row_number=row.row_number,
                store_found=store_found,
                existing_brand_id=str(existing_brand_id) if existing_brand_id else None,
                existing_brand_name=existing_name,
                action=action,
                reason=reason,
            )
        )

    summary = LinkPlanSummary(
        total_rows=len(entries),
        approved=approved_count,
        plannable_approved=plannable,
        pending=pending,
        on_hold=on_hold,
        rejected=rejected,
        unrecognized=unrecognized,
        blocked_approved=blocked,
        missing_evidence=missing_evidence,
        missing_store=missing_store,
        existing_linked_rows=existing_rows,
        conflicting_stores=len(conflicts),
    )
    return LinkPlan(tuple(entries), summary)


def load_store_ids(session: Any) -> set[str]:
    rows = session.execute(select(Store.id)).all()
    return {str(row[0]) for row in rows}


def load_store_links(session: Any) -> dict[str, StoreLinkState]:
    brand_names: dict[str, str] = {}
    brand_rows = session.execute(select(Brand.id, Brand.canonical_name)).all()
    for row in brand_rows:
        brand_names[str(row[0])] = str(row[1])
    rows = session.execute(select(Store.id, Store.brand_id)).all()
    links: dict[str, StoreLinkState] = {}
    for row in rows:
        store_id = str(row[0])
        brand_id = str(row[1]) if row[1] is not None else None
        links[store_id] = StoreLinkState(
            store_id=store_id,
            brand_id=brand_id,
            brand_name=brand_names.get(brand_id) if brand_id else None,
        )
    return links
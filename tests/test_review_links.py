"""Tests for reading review CSV data and building read-only link plans."""

from __future__ import annotations

import csv

from app.discovery.review_links import (
    DECISION_APPROVED,
    DECISION_ON_HOLD,
    DECISION_PENDING,
    DECISION_REJECTED,
    ReviewEntry,
    StoreLinkState,
    build_link_plan,
    parse_review_csv,
)


def _entry(store_id: str, brand: str, decision: str, evidence: str = "") -> ReviewEntry:
    return ReviewEntry(
        store_id=store_id,
        brand_name=brand,
        decision=decision,
        evidence=evidence,
        matched_alias="test-alias",
        row_number=1,
    )


def test_parse_review_csv_accepts_operator_columns(tmp_path) -> None:
    path = tmp_path / "review.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "review_id",
                "brand_name",
                "store_identifier",
                "review_decision",
                "official_evidence",
            ]
        )
        writer.writerow(
            [
                "BR-1",
                "스타벅스",
                "0c9a8a6e-9b40-4d9e-9a96-3d2e6f8f9d71",
                "APPROVED",
                "https://example.com/official",
            ]
        )
        writer.writerow(
            [
                "BR-2",
                "카페루나",
                "1d4b7f2a-3c4d-4e5f-8a6b-7c8d9e0f1a2b",
                "",
                "",
            ]
        )

    rows = parse_review_csv(path)

    assert len(rows) == 2
    assert rows[0].decision == DECISION_APPROVED
    assert rows[0].evidence == "https://example.com/official"
    assert rows[0].row_number == 2
    assert rows[1].decision == ""


def test_approved_candidate_is_plannable_only_with_evidence() -> None:
    plan = build_link_plan(
        [
            _entry("store-1", "스타벅스", DECISION_APPROVED, "official reference"),
            _entry("store-2", "카페루나", DECISION_APPROVED),
        ],
        store_ids={"store-1", "store-2"},
    )

    assert plan.summary.approved == 2
    assert plan.summary.plannable_approved == 1
    assert plan.summary.blocked_approved == 1
    assert plan.summary.missing_evidence == 1
    assert [entry.action for entry in plan.entries] == [
        "PROPOSE_LINK",
        "BLOCKED",
    ]


def test_unknown_store_cannot_be_linked() -> None:
    plan = build_link_plan(
        [_entry("missing", "스타벅스", DECISION_APPROVED, "evidence")],
        store_ids={"existing"},
    )

    entry = plan.entries[0]
    assert entry.store_found is False
    assert entry.action == "BLOCKED"
    assert plan.summary.missing_store == 1


def test_multiple_brand_approvals_for_one_store_conflict() -> None:
    plan = build_link_plan(
        [
            _entry("store-1", "스타벅스", DECISION_APPROVED, "evidence-a"),
            _entry("store-1", "카페루나", DECISION_APPROVED, "evidence-b"),
        ],
        store_ids={"store-1"},
    )

    assert plan.summary.conflicting_stores == 1
    assert plan.summary.blocked_approved == 2
    assert all(entry.action == "BLOCKED" for entry in plan.entries)


def test_existing_brand_link_is_preserved_and_not_overwritten() -> None:
    plan = build_link_plan(
        [
            _entry("store-1", "카페루나", DECISION_APPROVED, "evidence"),
        ],
        store_ids={"store-1"},
        existing_links={
            "store-1": StoreLinkState(
                store_id="store-1",
                brand_id="brand-1",
                brand_name="스타벅스",
            )
        },
    )

    entry = plan.entries[0]
    assert entry.existing_brand_name == "스타벅스"
    assert entry.action == "PRESERVE_EXISTING_BRAND"
    assert plan.summary.existing_linked_rows == 1
    assert plan.summary.plannable_approved == 0


def test_same_branded_store_is_marked_already_linked() -> None:
    plan = build_link_plan(
        [_entry("store-1", "스타벅스", DECISION_APPROVED, "evidence")],
        store_ids={"store-1"},
        existing_links={"store-1": StoreLinkState(store_id="store-1", brand_name="스타벅스")},
    )

    assert plan.entries[0].action == "ALREADY_LINKED"
    assert plan.entries[0].reason == "store already linked to this brand"


def test_pending_on_hold_and_rejected_do_not_become_write_actions() -> None:
    plan = build_link_plan(
        [
            _entry("s1", "스타벅스", DECISION_PENDING),
            _entry("s2", "카페루나", DECISION_ON_HOLD),
            _entry("s3", "파리바게뜨", DECISION_REJECTED),
        ]
    )

    assert plan.entries[0].action == "NO_LINK_CHANGE"
    assert plan.summary.pending == 1
    assert plan.summary.on_hold == 1
    assert plan.summary.rejected == 1
    assert plan.summary.plannable_approved == 0
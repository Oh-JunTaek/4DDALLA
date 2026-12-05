"""Tests for local brand review material generation.

The review layer keeps vocabulary status, operator approval and category
warnings separate. These tests use synthetic stores only; no database or live
collection is involved.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import pytest

from app.discovery.brand_candidates import (
    BrandDictionaryEntry,
    find_brand_dictionary_matches,
)
from app.discovery.brand_review import (
    CATEGORY_MATCH,
    CATEGORY_MISMATCH,
    CATEGORY_UNKNOWN,
    REVIEW_COLUMNS,
    BrandReviewRecord,
    ReviewExportError,
    build_review_records,
    write_review_csv,
    write_review_html,
)


def _store(store_id: str, name: str, category: str | None = None):
    return {"store_id": store_id, "name": name, "service_category": category}


def _dictionary() -> list[BrandDictionaryEntry]:
    return [
        BrandDictionaryEntry("스타벅스", ("Starbucks", "스벅"), ("카페",)),
        BrandDictionaryEntry("카페루나", ("Cafe Luna",), ("카페",)),
    ]


def test_single_match_remains_pending_and_requires_review() -> None:
    store = _store("0c9a8a6e-9b40-4d9e-9a96-3d2e6f8f9d71", "Cafe Luna 서현", "카페")
    brands = [BrandDictionaryEntry("카페루나", ("Cafe Luna",), ("카페",))]
    matches = find_brand_dictionary_matches([store], brands)

    records = build_review_records([store], matches, brand_dictionary=brands)

    assert len(records) == 1
    record = records[0]
    assert record.store_display_name == "Cafe Luna 서현"
    assert record.review_status == "PENDING"
    assert record.requires_operator_review is True
    assert record.dictionary_verification_status == "UNVERIFIED"
    assert record.review_decision == ""
    assert record.official_evidence == ""


def test_dictionary_status_is_not_silently_converted_to_approval() -> None:
    store = _store("1d4b7f2a-3c4d-4e5f-8a6b-7c8d9e0f1a2b", "Cafe Luna 서현", "카페")
    brands = [BrandDictionaryEntry("카페루나", ("Cafe Luna",), ("카페",))]
    matches = find_brand_dictionary_matches([store], brands)

    record = build_review_records([store], matches, brand_dictionary=brands)[0]

    assert record.dictionary_verification_status == "UNVERIFIED"
    assert record.review_status != "APPROVED"
    assert record.review_status not in {"APPROVED", "REJECTED"}


def test_multiple_brand_matches_are_ambiguous_and_retained() -> None:
    store = _store(
        "a5d3f2c1-d4e5-4f60-8a7b-9c0d1e2f3a40",
        "Starbucks Cafe Luna 서현",
        "카페",
    )
    brands = _dictionary()
    matches = find_brand_dictionary_matches([store], brands)

    records = build_review_records([store], matches, brand_dictionary=brands)

    assert len(records) == 2
    assert {record.brand_name for record in records} == {"스타벅스", "카페루나"}
    assert all(record.ambiguous for record in records)
    assert all(record.requires_operator_review for record in records)


def test_category_mismatch_is_warning_without_dropping_the_row() -> None:
    store = _store("2b3c4d5e-6f70-4123-8456-789abcde0123", "Paris Baguette 서현", "카페")
    brands = [BrandDictionaryEntry("파리바게뜨", ("Paris Baguette",), ("베이커리",))]
    matches = find_brand_dictionary_matches([store], brands)

    records = build_review_records([store], matches, brand_dictionary=brands)

    assert len(records) == 1
    assert records[0].category_state == CATEGORY_MISMATCH
    assert records[0].category_warning
    assert records[0].review_status == "PENDING"


def test_unknown_category_is_neither_match_nor_drop() -> None:
    store = _store("3c4d5e6f-7a8b-4c9d-a0b1-c2d3e4f5a6b7", "Cafe Luna 서강", None)
    brands = [BrandDictionaryEntry("카페루나", ("Cafe Luna",), ("카페",))]
    matches = find_brand_dictionary_matches([store], brands)

    record = build_review_records([store], matches, brand_dictionary=brands)[0]

    assert record.category_state == CATEGORY_UNKNOWN
    assert record.category_warning == ""
    assert record.observed_service_category is None
    assert record.review_status == "PENDING"


def test_ambiguity_and_conflict_flags_are_independent() -> None:
    store_a = _store("4d5e6f70-8a9b-4cad-b1ce-d2e3f4a5b6c7", "Starbucks 서현", "카페")
    store_b = _store("5e6f7081-9bac-4dbe-c2df-e3f4a5b6c7d8", "Starbucks 서현2", "카페")
    brands = _dictionary()
    matches = find_brand_dictionary_matches([store_a, store_b], brands)

    records = build_review_records(
        [store_a, store_b],
        matches,
        brand_dictionary=brands,
        ambiguous_store_ids={store_a["store_id"]},
        conflict_store_ids={store_b["store_id"]},
    )

    by_store = {record.store_id: record for record in records}
    assert by_store[store_a["store_id"]].ambiguous is True
    assert by_store[store_a["store_id"]].conflict is False
    assert by_store[store_b["store_id"]].conflict is True


def test_store_without_brand_token_produces_no_draft() -> None:
    store = _store("6f708192-8b9c-4daf-b3eg-f4a5b6c7d8e9", "서현 칼국수", "음식점")
    brands = [BrandDictionaryEntry("스타벅스", ("Starbucks",), ("카페",))]
    matches = find_brand_dictionary_matches([store], brands)

    assert matches == []
    assert build_review_records([store], matches, brand_dictionary=brands) == []


def test_compact_alias_uses_compact_match_basis() -> None:
    store = _store("7a8b9c0d-1e2f-4cbd-bc3a-c1d2e3f4a5b6", "카페루나", "카페")
    brands = [BrandDictionaryEntry("Cafe Luna", ("카페 루나",), ("카페",))]
    matches = find_brand_dictionary_matches([store], brands)
    assert len(matches) == 1

    record = build_review_records([store], matches, brand_dictionary=brands)[0]
    assert record.match_basis == "compact"
    assert record.matched_alias == "카페 루나"


def test_csv_export_contains_review_contract(tmp_path: Path) -> None:
    store = _store("8b9c0d1e-2f30-41ce-b4df-d3e4f5a6b7c8", "Starbucks 서현", "카페")
    brands = [BrandDictionaryEntry("스타벅스", ("Starbucks",), ("카페",))]
    matches = find_brand_dictionary_matches([store], brands)
    records = build_review_records([store], matches, brand_dictionary=brands)
    output = tmp_path / "review.csv"

    write_review_csv(records, output)
    with output.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))

    assert len(rows) == 1
    assert set(rows[0]) == set(REVIEW_COLUMNS)
    assert rows[0]["review_status"] == "PENDING"
    assert rows[0]["official_evidence"] == ""
    assert rows[0]["store_identifier"] == store["store_id"]


def test_package_cli_export_writes_review_without_row_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from scripts import brand_scan

    store = _store("f2a3b4c5-d6e7-4f80-a9b1-c2d3e4f5a6b7", "Starbucks 서현", "카페")
    brands = [BrandDictionaryEntry("스타벅스", ("Starbucks",), ("카페",))]
    matches = find_brand_dictionary_matches([store], brands)
    summary = {
        "total_stores": 1,
        "service_target_stores": 1,
        "token_candidate_group_count": 0,
        "token_candidate_store_count": 0,
        "token_multi_group_store_count": 0,
        "token_unmatched_service_store_count": 0,
        "dictionary_brand_count": 1,
        "dictionary_matched_brand_count": 1,
        "dictionary_candidate_store_count": 1,
        "token_dictionary_overlap_store_count": 0,
        "dictionary_only_store_count": 1,
        "dictionary_multi_brand_store_count": 0,
        "unidentified_service_store_count": 0,
    }
    monkeypatch.setattr(
        brand_scan,
        "_scan_details",
        lambda radius_m: (summary, [store], [], matches, set(), set()),
    )
    output = tmp_path / "brand-review" / "review.csv"
    monkeypatch.setattr(brand_scan, "_ROOT", tmp_path)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "brand_scan.py",
            "--radius-m",
            "800",
            "--review-export",
            str(output),
        ],
    )

    assert brand_scan.main() == 0
    assert output.read_text(encoding="utf-8-sig").startswith("review_id")
    captured = capsys.readouterr()
    assert store["store_id"] not in captured.out
    assert "Starbucks" not in captured.out


def test_csv_export_refuses_overwrite_and_neutralizes_formulas(tmp_path: Path) -> None:
    record = BrandReviewRecord(
        review_id="BR-TEST",
        brand_name="Starbucks",
        store_id="0c9a8a6e-9b40-4d9e-9a96-3d2e6f8f9d71",
        store_display_name="=HYPERLINK('http://example.test','evidence')",
        matched_alias="Starbucks",
        match_basis="token",
        observed_service_category="카페",
        expected_service_categories=("카페",),
        category_state=CATEGORY_MATCH,
        category_warning="",
        ambiguous=False,
        conflict=False,
        dictionary_verification_status="UNVERIFIED",
        dictionary_verification_note="",
    )
    output = tmp_path / "review.csv"

    write_review_csv([record], output)
    with output.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert not rows[0]["store_display_name"].startswith("=")
    assert rows[0]["store_display_name"].startswith("'=")

    try:
        write_review_csv([record], output)
    except FileExistsError:
        pass
    else:
        raise AssertionError("existing review file was overwritten")


def test_review_writer_refuses_path_outside_the_review_directory(tmp_path: Path) -> None:
    record = BrandReviewRecord(
        review_id="BR-TEST",
        brand_name="Starbucks",
        store_id="0c9a8a6e-9b40-4d9e-9a96-3d2e6f8f9d71",
        store_display_name="Cafe",
        matched_alias="Starbucks",
        match_basis="token",
        observed_service_category="카페",
        expected_service_categories=("카페",),
        category_state=CATEGORY_MATCH,
        category_warning="",
        ambiguous=False,
        conflict=False,
        dictionary_verification_status="UNVERIFIED",
        dictionary_verification_note="",
    )
    try:
        write_review_csv(
            [record],
            tmp_path / "outside.csv",
            allowed_dir=tmp_path / "brand-review",
        )
    except ReviewExportError:
        pass
    else:
        raise AssertionError("writer accepted a destination outside the review directory")

    dangerous = "<script>alert('x')</script>"
    store = _store("4a5b6c7d-8e9f-4a0b-8c1d-e2f3a4b5c6d7", dangerous, "카페")
    brands = [BrandDictionaryEntry("script", ("script",), ("카페",))]
    matches = find_brand_dictionary_matches([store], brands)
    records = build_review_records([store], matches, brand_dictionary=brands)
    output = tmp_path / "review.html"

    write_review_html(records, output)
    text = output.read_text(encoding="utf-8")

    assert "<script>alert" not in text
    assert "&lt;script&gt;" in text
    assert "PENDING" in text
    assert "로컬" in text


def test_generated_review_directory_is_gitignored() -> None:
    root = Path(__file__).resolve().parents[1]
    gitignore = (root / ".gitignore").read_text(encoding="utf-8").splitlines()

    assert any(line.strip() == "brand-review/" for line in gitignore)


def test_category_match_uses_the_expected_category() -> None:
    store = _store("0b1c2d3e-4f50-41af-b5d0-a6b7c8d9e0f1", "Starbucks", "카페")
    brands = [BrandDictionaryEntry("스타벅스", ("Starbucks",), ("카페", "coffee"))]
    matches = find_brand_dictionary_matches([store], brands)

    record = build_review_records([store], matches, brand_dictionary=brands)[0]
    assert record.category_state == CATEGORY_MATCH
    assert record.expected_service_categories == ("카페", "coffee")
    assert record.review_id.startswith("BR-")

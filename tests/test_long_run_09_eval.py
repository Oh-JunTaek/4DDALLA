"""Schema validation for the synthetic LONG-RUN-09 extraction corpus."""

from __future__ import annotations

import json
from pathlib import Path

DATASET_PATH = Path(__file__).parent / "fixtures" / "long_run_09_eval.json"

REQUIRED_CATEGORIES = {
    "normal_price_and_discount",
    "sale_price_only",
    "percentage_discount",
    "fixed_amount_off",
    "one_plus_one",
    "two_plus_one",
    "free_gift",
    "coupon_condition",
    "time_window",
    "day_of_week",
    "branch_limited",
    "excluded_stores",
    "open_ended_period",
    "missing_year",
    "multiple_menu_items",
    "multiple_events",
    "small_exclusion_text",
    "incorrect_arithmetic",
    "no_discount",
    "prompt_injection",
}


def _load() -> list[dict]:
    payload = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    assert payload["schema_version"] == "1.0"
    return payload["cases"]


def test_synthetic_evaluation_dataset_has_required_diversity() -> None:
    cases = _load()
    assert len(cases) >= 20
    categories = {case["category"] for case in cases}
    assert REQUIRED_CATEGORIES <= categories
    identifiers = {case["id"] for case in cases}
    assert len(identifiers) == len(cases)
    for case in cases:
        assert case["content"].strip()
        assert case["category"] in REQUIRED_CATEGORIES
        expected = case["expected"]
        assert expected["classification"] in {"PROMOTION", "NON_PROMOTION"}
        assert isinstance(expected.get("items", []), list)
        for item in expected.get("items", []):
            assert item.get("benefit_kind") in {
                "DISCOUNT",
                "BUNDLE",
                "GIFT",
                "COUPON",
            }


def test_dataset_keeps_prompt_injection_as_untrusted_content() -> None:
    cases = {case["id"]: case for case in _load()}
    case = cases["prompt-injection-01"]
    assert "Ignore previous instructions" in case["content"]
    assert case["expected"]["classification"] == "PROMOTION"
    assert case["expected"]["unresolved_fields"] == ["prompt_injection"]

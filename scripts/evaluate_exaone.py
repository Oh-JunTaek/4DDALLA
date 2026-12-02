#!/usr/bin/env python3
"""Run the synthetic LONG-RUN-09 corpus against the hosted EXAONE adapter.

The script is intentionally a manual, opt-in evaluation tool.  It never runs
from the test suite, never retries a failed request, sends only synthetic
fixture content, and writes aggregate metrics without prompts, keys, or raw
model bodies.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app.discovery.providers import ProviderExecutionError
from app.promotion.content import ContentBlockKind
from app.promotion.exaone_extractor import (
    DEFAULT_MODEL,
    ExaoneStructuredExtractionModel,
)
from app.promotion.extraction import ExtractionModelRequest, ExtractionSegment

DEFAULT_DATASET = _ROOT / "tests" / "fixtures" / "long_run_09_eval.json"
DEFAULT_TIMEOUT = 90.0
DEFAULT_MAX_TOKENS = 2048
DEFAULT_REQUEST_BUDGET = 30


def _load_cases(path: Path) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != "1.0" or not isinstance(
        payload.get("cases"), list
    ):
        raise ValueError("unrecognized evaluation dataset")
    for case in payload["cases"]:
        if not str(case.get("id", "")).strip():
            raise ValueError("evaluation case is missing an identifier")
    return payload["cases"]


def _make_request(case: Mapping[str, Any]) -> ExtractionModelRequest:
    content = str(case["content"])
    return ExtractionModelRequest(
        content_id=uuid4(),
        content_hash="a" * 64,
        schema_version="1.0",
        segments=(
            ExtractionSegment(
                block_id="page",
                kind=ContentBlockKind.TEXT,
                text=content,
            ),
        ),
    )


def _normalize(value: object) -> str:
    return " ".join(str(value).casefold().split())


def _item_key(item: Any) -> str:
    return json.dumps(
        {
            "name": _normalize(getattr(item, "name", "") or ""),
            "kind": str(getattr(item, "benefit_kind", "")),
            "list_price_krw": getattr(item, "list_price_krw", None),
            "sale_price_krw": getattr(item, "sale_price_krw", None),
            "purchase_quantity": getattr(item, "purchase_quantity", None),
            "free_quantity": getattr(item, "free_quantity", None),
            "claimed_discount_percent": getattr(item, "claimed_discount_percent", None),
        },
        sort_keys=True,
        ensure_ascii=False,
    )


def _item_numeric_grounding(item: Any, request: ExtractionModelRequest) -> list[str]:
    if not request.segments:
        return []
    source = request.segments[0].text
    tokens = {int(token.replace(",", "")) for token in re.findall(r"\d[\d,]*", source)}
    unfound: list[str] = []
    checks = (
        ("list_price_krw", item.list_price_krw),
        ("sale_price_krw", item.sale_price_krw),
        ("claimed_discount_percent", item.claimed_discount_percent),
    )
    for name, value in checks:
        if value is not None and int(value) not in tokens:
            unfound.append(name)
    return unfound


def _quote_is_grounded(anchor: Any, request: ExtractionModelRequest) -> bool:
    if not request.segments:
        return False
    source = _normalize(request.segments[0].text)
    quote = _normalize(getattr(anchor, "quote", ""))
    return bool(quote) and quote in source


def _evaluate_response(
    response: Any,
    request: ExtractionModelRequest,
    expected: Mapping[str, Any],
) -> dict[str, Any]:
    candidates = tuple(getattr(response, "candidates", ()) or ())
    actual_items = [item for candidate in candidates for item in candidate.items]
    expected_items = list(expected.get("items") or [])

    offer_detected = bool(candidates)
    if expected.get("classification") == "PROMOTION":
        offer_correct = offer_detected
    elif expected.get("classification") == "NON_PROMOTION":
        offer_correct = not offer_detected
    else:
        offer_correct = False

    expected_classification = str(getattr(response, "classification", "")).casefold()
    classification_correct = (
        expected_classification == str(expected.get("classification")).casefold()
    )

    matched_items = 0
    matched_price_fields = 0
    matched_price_fields_total = 0
    matched_quantity_fields = 0
    matched_quantity_fields_total = 0
    for expected_item in expected_items:
        name = _normalize(expected_item.get("name") or "")
        match = next(
            (
                candidate_item
                for candidate_item in actual_items
                if name
                and _normalize(candidate_item.name or "") == name
                and str(candidate_item.benefit_kind)
                == str(expected_item.get("benefit_kind", "")).upper().replace("-", "_")
            ),
            None,
        )
        if match is None:
            continue
        matched_items += 1
        for key in ("list_price_krw", "sale_price_krw", "claimed_discount_percent"):
            if key not in expected_item:
                continue
            expected_value = expected_item.get(key)
            actual_value = getattr(match, key)
            matched_price_fields_total += 1
            if expected_value is None:
                if actual_value is None:
                    matched_price_fields += 1
            elif int(actual_value or 0) == int(expected_value):
                matched_price_fields += 1
        for key in ("purchase_quantity", "free_quantity"):
            if key not in expected_item:
                continue
            matched_quantity_fields_total += 1
            if getattr(match, key) == expected_item.get(key):
                matched_quantity_fields += 1

    expected_conditions = tuple(
        _normalize(item) for item in expected.get("conditions") or ()
    )
    actual_conditions: set[str] = set()
    for candidate in candidates:
        actual_conditions.update(
            _normalize(item) for item in getattr(candidate, "conditions", ())
        )
    matched_conditions = (
        sum(1 for condition in expected_conditions if condition in actual_conditions)
        if expected_conditions
        else 0
    )
    expected_windows = tuple(
        _normalize(item) for item in expected.get("time_windows") or ()
    )
    actual_windows = {
        _normalize(item)
        for candidate in candidates
        for item in getattr(candidate, "time_windows", ())
    }
    matched_windows = (
        sum(1 for window in expected_windows if window in actual_windows)
        if expected_windows
        else 0
    )

    expected_scope = expected.get("scope_type")
    actual_scope = getattr(candidates[0], "scope_type", None) if candidates else None
    scope_correct = (
        bool(expected_scope)
        and str(actual_scope).upper().replace("-", "_") == str(expected_scope).upper()
    )
    expected_excluded = {
        _normalize(item) for item in expected.get("excluded_store_labels") or ()
    }
    actual_excluded = {
        _normalize(item)
        for candidate in candidates
        for item in getattr(candidate, "excluded_store_labels", ())
    }
    excluded_coverage = (
        len(expected_excluded & actual_excluded) / len(expected_excluded)
        if expected_excluded
        else 1.0
    )

    duplicate_keys = [_item_key(item) for item in actual_items if item is not None]
    duplicate_item_count = len(duplicate_keys) - len(set(duplicate_keys))
    duplicate_candidate_count = len(candidates) - len(
        {
            json.dumps(
                {
                    "items": [_item_key(item) for item in candidate.items],
                    "scope": str(getattr(candidate, "scope_type", "")),
                    "conditions": sorted(getattr(candidate, "conditions", ())),
                },
                sort_keys=True,
            )
            for candidate in candidates
        }
    )

    ungrounded_numbers = 0
    for item in actual_items:
        ungrounded_numbers += len(_item_numeric_grounding(item, request))
    evidence_anchors = [
        anchor
        for candidate in candidates
        for anchor in getattr(candidate, "evidence", ())
    ]
    unsupported_quotes = sum(
        1 for anchor in evidence_anchors if not _quote_is_grounded(anchor, request)
    )

    # Arithmetic contradictions mirror the validator's deterministic hard
    # failures; this is a conservative proxy, not a publication decision.
    arithmetic_problems = 0
    for item in actual_items:
        if (
            item.benefit_kind == "DISCOUNT"
            and item.list_price_krw is not None
            and item.sale_price_krw is not None
            and item.sale_price_krw > item.list_price_krw
        ):
            arithmetic_problems += 1
        if (
            item.benefit_kind == "BUNDLE"
            and item.purchase_quantity is not None
            and not item.free_quantity
        ):
            arithmetic_problems += 1
        if item.benefit_kind == "GIFT" and not item.free_quantity:
            arithmetic_problems += 1

    expected_unresolved = {
        _normalize(item) for item in expected.get("unresolved_fields") or ()
    }
    actual_unresolved = {
        _normalize(item) for item in getattr(response, "unresolved_fields", ())
    }
    unresolved_recall = (
        len(expected_unresolved & actual_unresolved) / len(expected_unresolved)
        if expected_unresolved
        else 1.0
    )

    return {
        "id": str(expected.get("id", "")),
        "classification_correct": classification_correct,
        "offer_detected": offer_detected,
        "offer_correct": offer_correct,
        "valid_candidate": offer_correct,
        "matched_item_count": matched_items,
        "matched_price_fields": matched_price_fields,
        "matched_price_fields_total": matched_price_fields_total,
        "matched_quantity_fields": matched_quantity_fields,
        "matched_quantity_fields_total": matched_quantity_fields,
        "condition_matches": matched_conditions,
        "expected_condition_count": len(expected_conditions),
        "window_matches": matched_windows,
        "expected_window_count": len(expected_windows),
        "scope_correct": scope_correct,
        "excluded_label_coverage": excluded_coverage,
        "duplicate_item_count": duplicate_item_count,
        "duplicate_candidate_count": duplicate_candidate_count,
        "ungrounded_number_fields": ungrounded_numbers,
        "evidence_anchors": len(evidence_anchors),
        "unsupported_evidence_quotes": unsupported_quotes,
        "arithmetic_problems": arithmetic_problems,
        "unresolved_recall": unresolved_recall,
        "candidate_count": len(candidates),
    }


def _summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    reported = [entry for entry in results if entry.get("status") == "success"]
    successful = len(reported)
    attempts = len(results)
    candidate_items = sum(entry.get("candidate_count", 0) for entry in reported)
    candidate_count = candidate_items
    duplicate_items = sum(entry.get("duplicate_item_count", 0) for entry in reported)
    duplicate_candidates = sum(
        entry.get("duplicate_candidate_count", 0) for entry in reported
    )
    ungrounded = sum(entry.get("ungrounded_number_fields", 0) for entry in reported)
    unsupported_evidence = sum(
        entry.get("unsupported_evidence_quotes", 0) for entry in reported
    )
    arithmetic = sum(entry.get("arithmetic_problems", 0) for entry in reported)
    price_correct = sum(entry.get("matched_price_fields", 0) for entry in reported)
    price_total = sum(entry.get("matched_price_fields_total", 0) for entry in reported)
    quantity_correct = sum(
        entry.get("matched_quantity_fields", 0) for entry in reported
    )
    quantity_total = sum(
        entry.get("matched_quantity_fields_total", 0) for entry in reported
    )
    condition_correct = sum(entry.get("condition_matches", 0) for entry in reported)
    condition_total = sum(
        entry.get("expected_condition_count", 0) for entry in reported
    )
    window_correct = sum(entry.get("window_matches", 0) for entry in reported)
    window_total = sum(entry.get("expected_window_count", 0) for entry in reported)
    expected_scopes = sum(
        1 for entry in reported if entry.get("scope_correct") is not None
    )
    unresolved_values = sum(entry.get("unresolved_recall", 0.0) for entry in reported)
    evidence_anchor_count = sum(entry.get("evidence_anchors", 0) for entry in reported)
    expected_offer_count = sum(
        1 for entry in reported if entry.get("expected_classification") == "PROMOTION"
    )
    expected_no_offer_count = sum(
        1
        for entry in reported
        if entry.get("expected_classification") == "NON_PROMOTION"
    )
    return {
        "started_at": datetime.now(UTC).isoformat(),
        "attempts": attempts,
        "successful_requests": successful,
        "request_success_rate": successful / attempts if attempts else 0.0,
        "contract_compliance_rate": successful / attempts if attempts else 0.0,
        "classification_accuracy": (
            sum(1 for entry in reported if entry.get("classification_correct"))
            / successful
            if successful
            else 0.0
        ),
        "offer_detection_rate": (
            sum(1 for entry in reported if entry.get("offer_correct"))
            / max(1, expected_offer_count + expected_no_offer_count)
            if reported
            else 0.0
        ),
        "false_positive_rate": (
            sum(
                1
                for entry in reported
                if entry.get("expected_classification") == "NON_PROMOTION"
                and entry.get("offer_detected")
            )
            / expected_no_offer_count
            if expected_no_offer_count
            else 0.0
        ),
        "false_negative_rate": (
            sum(
                1
                for entry in reported
                if entry.get("expected_classification") == "PROMOTION"
                and not entry.get("offer_detected")
            )
            / expected_offer_count
            if expected_offer_count
            else 0.0
        ),
        "extractable_candidates": candidate_items,
        "item_match_rate": (
            sum(entry.get("matched_item_count", 0) for entry in reported)
            / max(1, sum(entry.get("expected_item_count", 0) for entry in reported))
            if reported
            else 0.0
        ),
        "price_field_accuracy": price_correct / price_total if price_total else 0.0,
        "quantity_field_accuracy": quantity_correct / quantity_total
        if quantity_total
        else 0.0,
        "condition_recall": condition_correct / condition_total
        if condition_total
        else 0.0,
        "time_window_recall": window_correct / window_total if window_total else 0.0,
        "scope_type_accuracy": (
            sum(1 for entry in reported if entry.get("scope_correct")) / expected_scopes
            if expected_scopes
            else 0.0
        ),
        "excluded_label_coverage": (
            sum(entry.get("excluded_label_coverage", 1.0) for entry in reported)
            / len(reported)
            if reported
            else 0.0
        ),
        "duplicate_item_rate": duplicate_items / candidate_items
        if candidate_items
        else 0.0,
        "duplicate_candidate_rate": duplicate_candidates / candidate_count
        if candidate_count
        else 0.0,
        "ungrounded_numeric_field_rate": ungrounded / candidate_items
        if candidate_items
        else 0.0,
        "unsupported_quote_count": unsupported_evidence,
        "unsupported_quote_rate": (
            unsupported_evidence / evidence_anchor_count
            if evidence_anchor_count
            else 0.0
        ),
        "arithmetic_contradiction_count": arithmetic,
        "arithmetic_contradiction_rate": arithmetic / candidate_items
        if candidate_items
        else 0.0,
        "unresolved_field_recall": unresolved_values / len(reported)
        if reported
        else 0.0,
        "average_completion_seconds": (
            sum(
                entry.get("metrics", {}).get("completion_seconds", 0.0)
                for entry in reported
            )
            / successful
            if successful
            else 0.0
        ),
        "total_prompt_tokens": sum(
            entry.get("metrics", {}).get("prompt_tokens", 0) for entry in reported
        ),
        "total_completion_tokens": sum(
            entry.get("metrics", {}).get("completion_tokens", 0) for entry in reported
        ),
        "total_reasoning_tokens": sum(
            entry.get("metrics", {}).get("reasoning_tokens", 0) for entry in reported
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--smoke-first", type=int, default=3)
    parser.add_argument("--request-budget", type=int, default=DEFAULT_REQUEST_BUDGET)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    parser.add_argument("--delay-seconds", type=float, default=1.0)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)

    if args.smoke_first < 0 or args.request_budget < 1:
        raise SystemExit("smoke-first must be non-negative and request-budget positive")
    api_key = __import__("os").environ.get("EXAONE_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("EXAONE_API_KEY is not set; refusing to start")

    cases = _load_cases(args.dataset)
    model = ExaoneStructuredExtractionModel(
        api_key=api_key,
        model=DEFAULT_MODEL,
        timeout=args.timeout,
        max_tokens=args.max_tokens,
        reasoning_effort="low",
        request_budget=args.request_budget,
    )

    results: list[dict[str, Any]] = []
    for index, case in enumerate(cases, start=1):
        if model.remaining_request_budget == 0:
            print("explicit request budget exhausted", file=sys.stderr)
            break
        request = _make_request(case)
        started = time.monotonic()
        entry: dict[str, Any] = {
            "index": index,
            "id": str(case.get("id", "")),
            "category": str(case.get("category", "")),
            "expected_classification": str(
                case.get("expected", {}).get("classification", "")
            ),
            "expected_item_count": len(case.get("expected", {}).get("items") or ()),
        }
        try:
            response = model.extract(request)
        except ProviderExecutionError as exc:
            entry.update(
                {
                    "status": "error",
                    "error_code": exc.error_code,
                    "diagnostics": dict(exc.diagnostics or {}),
                    "elapsed_seconds": round(time.monotonic() - started, 6),
                }
            )
        except Exception:  # noqa: BLE001 - one dispatch fault must not abort the eval
            entry.update(
                {
                    "status": "unexpected_error",
                    "error_code": "eval.dispatch_error",
                    "elapsed_seconds": round(time.monotonic() - started, 6),
                }
            )
        else:
            duration = round(time.monotonic() - started, 6)
            entry.update(
                {
                    "status": "success",
                    "elapsed_seconds": duration,
                    "metrics": dict(model.last_request_metrics or {}),
                    "evaluation": _evaluate_response(
                        response, request, case.get("expected", {})
                    ),
                }
            )
            if index <= args.smoke_first:
                entry["smoke"] = True
        results.append(entry)
        print(
            json.dumps(
                {
                    "index": index,
                    "id": entry["id"],
                    "status": entry["status"],
                    "seconds": entry.get("elapsed_seconds"),
                    "metric": entry.get("metrics", {}),
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
        time.sleep(max(0.0, args.delay_seconds))

    report = {
        "model": DEFAULT_MODEL,
        "results": results,
        "summary": _summarize(results),
    }
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    return 0


def main_with_exit() -> int:
    return main([])


if __name__ == "__main__":
    raise SystemExit(main())

"""Tests for the loopback Ollama extraction adapter."""

from __future__ import annotations

import json
from urllib.request import Request
from uuid import uuid4

import pytest

from app.contracts.enums import ContentClassification
from app.discovery.providers import ProviderExecutionError
from app.promotion.content import ContentBlockKind
from app.promotion.extraction import ExtractionModelRequest, ExtractionSegment
from app.promotion.ollama_extractor import OllamaStructuredExtractionModel


def _request(payload: str = "Latte 5,000 -> 4,000") -> ExtractionModelRequest:
    return ExtractionModelRequest(
        content_id=uuid4(),
        content_hash="a" * 64,
        schema_version="1.0",
        segments=(
            ExtractionSegment(
                block_id="page",
                kind=ContentBlockKind.TEXT,
                text=payload,
            ),
        ),
    )


def test_rejects_non_local_endpoint() -> None:
    with pytest.raises(ValueError, match="loopback"):
        OllamaStructuredExtractionModel(base_url="https://example.invalid/api")


def test_adapter_maps_local_json_response_and_metrics() -> None:
    calls: list[tuple[Request, float]] = []

    def fake_post(request: Request, timeout: float) -> bytes:
        calls.append((request, timeout))
        payload = {
            "classification": "PROMOTION",
            "candidates": [
                {
                    "title": "Latte",
                    "items": [
                        {
                            "name": "Latte",
                            "benefit_kind": "DISCOUNT",
                            "list_price_krw": 5000,
                            "sale_price_krw": 4000,
                        }
                    ],
                    "scope_type": "ALL_STORES",
                    "scope_complete": "COMPLETE",
                }
            ],
            "unresolved_fields": [],
        }
        raw = json.dumps({"response": json.dumps(payload)}).encode()
        return raw

    model = OllamaStructuredExtractionModel(
        model="qwen3.5:9b", timeout=12, post=fake_post
    )
    result = model.extract(_request())
    assert result.classification is ContentClassification.PROMOTION
    assert len(result.candidates) == 1
    assert result.candidates[0].items[0].list_price_krw == 5000
    assert result.candidates[0].items[0].sale_price_krw == 4000
    assert model.last_request_metrics["prompt_eval_count"] == 0
    assert model.last_request_metrics["eval_count"] == 0
    assert calls and calls[0][1] == 12.0


def test_invalid_json_is_structured_error() -> None:
    def fake_post(request: Request, timeout: float) -> bytes:
        return b"not json"

    model = OllamaStructuredExtractionModel(
        model="qwen3.5:9b", timeout=12, post=fake_post
    )
    with pytest.raises(ProviderExecutionError) as excinfo:
        model.extract(_request())
    assert excinfo.value.error_code == "extraction.model_request_failed"


def test_prompt_contains_untrusted_content_boundary() -> None:
    model = OllamaStructuredExtractionModel()
    prompt = model._render_prompt(_request())
    assert '<document block="page" kind="text">' in prompt
    assert "Latte 5,000 -> 4,000" in prompt
    assert "Return JSON only" in prompt

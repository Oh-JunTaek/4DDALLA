"""Tests for the loopback Ollama extraction adapter."""

from __future__ import annotations

import json
from urllib.error import HTTPError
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
    calls: list[Request] = []

    def fake_post(request: Request, timeout: float) -> bytes:
        calls.append(request)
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
        body = json.dumps({"response": json.dumps(payload)}).encode()
        return body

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
    assert calls and calls[0] is not None


def test_invalid_model_json_is_structured_error_with_timing() -> None:
    def fake_post(request: Request, timeout: float) -> bytes:
        payload = {"response": "this is not JSON", "done_reason": "stop"}
        return json.dumps(payload).encode()

    model = OllamaStructuredExtractionModel(
        model="qwen3.5:9b", timeout=12, post=fake_post
    )
    with pytest.raises(ProviderExecutionError) as excinfo:
        model.extract(_request())
    error = excinfo.value
    assert error.error_code == "extraction.model.json_parse_failed"
    assert error.diagnostics is not None
    assert error.diagnostics["elapsed_seconds"] is not None


def test_empty_response_is_structured_error() -> None:
    model = OllamaStructuredExtractionModel(
        model="qwen3.5:9b",
        timeout=12,
        post=lambda *_args, **_kwargs: json.dumps({"response": ""}).encode(),
    )
    with pytest.raises(ProviderExecutionError) as excinfo:
        model.extract(_request())
    assert excinfo.value.error_code == "extraction.model.empty_response"


def test_truncation_is_not_converted_to_success() -> None:
    def fake_post(request: Request, timeout: float) -> bytes:
        body = {"response": "{}", "done_reason": "length"}
        return json.dumps(body).encode()

    model = OllamaStructuredExtractionModel(
        model="qwen3.5:9b", timeout=12, post=fake_post
    )
    with pytest.raises(ProviderExecutionError) as excinfo:
        model.extract(_request())
    assert excinfo.value.error_code == "extraction.model.truncated"
    assert excinfo.value.diagnostics and excinfo.value.diagnostics.get("elapsed_seconds") is not None


def test_timeout_and_unreachable_errors_are_not_conflated() -> None:
    def timeout_post(request: Request, timeout: float) -> bytes:
        raise TimeoutError("deadline")

    timed = OllamaStructuredExtractionModel(
        model="qwen3.5:9b", timeout=12, post=timeout_post
    )
    with pytest.raises(ProviderExecutionError) as timeout_error:
        timed.extract(_request())
    assert timeout_error.value.error_code == "extraction.model.timeout"

    def refused_post(request: Request, timeout: float) -> bytes:
        raise ConnectionRefusedError("no local server")

    unreachable = OllamaStructuredExtractionModel(
        model="qwen3.5:9b", timeout=12, post=refused_post
    )
    with pytest.raises(ProviderExecutionError) as connection_error:
        unreachable.extract(_request())
    assert connection_error.value.error_code == "extraction.model.connection_failed"


def test_http_status_is_kept_out_of_attempt_text_but_available() -> None:
    def http_post(request: Request, timeout: float) -> bytes:
        raise HTTPError("http://127.0.0.1:11434/api/generate", 500, "boom", {}, None)

    model = OllamaStructuredExtractionModel(
        model="qwen3.5:9b", timeout=12, post=http_post
    )
    with pytest.raises(ProviderExecutionError) as excinfo:
        model.extract(_request())
    assert excinfo.value.error_code == "extraction.model.http_error"
    assert excinfo.value.http_status == 500


def test_prompt_contains_untrusted_content_boundary() -> None:
    model = OllamaStructuredExtractionModel()
    prompt = model._render_prompt(_request())
    assert '<document block="page" kind="text">' in prompt
    assert "Latte 5,000 -> 4,000" in prompt
    assert "Return JSON only" in prompt
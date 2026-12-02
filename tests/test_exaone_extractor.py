"""Tests for the hosted K-EXAONE 2.5 extraction adapter."""

from __future__ import annotations

import json
from urllib.error import HTTPError
from urllib.request import Request
from uuid import uuid4

import pytest

from app.contracts.enums import ContentClassification
from app.discovery.providers import ProviderExecutionError
from app.promotion.content import ContentBlockKind
from app.promotion.exaone_extractor import (
    DEFAULT_MODEL,
    ExaoneStructuredExtractionModel,
    build_structured_extraction_model,
)
from app.promotion.extraction import ExtractionModelRequest, ExtractionSegment

_API_KEY = "synthetic-exaone-key"
_BODY = {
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


def _request() -> ExtractionModelRequest:
    return ExtractionModelRequest(
        content_id=uuid4(),
        content_hash="a" * 64,
        schema_version="1.0",
        segments=(
            ExtractionSegment(
                block_id="page",
                kind=ContentBlockKind.TEXT,
                text="Latte 5,000 -> 4,000",
            ),
        ),
    )


def _envelope(**overrides) -> bytes:
    payload = {
        "id": "synthetic-completion",
        "object": "chat.completion",
        "choices": [
            {
                "index": 0,
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": json.dumps(_BODY)},
            }
        ],
        "usage": {
            "prompt_tokens": 120,
            "completion_tokens": 60,
            "total_tokens": 180,
            "reasoning_tokens": 24,
        },
    }
    payload.update(overrides)
    return json.dumps(payload).encode("utf-8")


def test_adapter_maps_openai_response_and_metrics() -> None:
    requests: list[Request] = []

    def fake_post(request: Request, timeout: float) -> bytes:
        requests.append(request)
        return _envelope()

    model = ExaoneStructuredExtractionModel(
        api_key=_API_KEY, timeout=12, post=fake_post
    )
    result = model.extract(_request())

    assert result.classification is ContentClassification.PROMOTION
    assert len(result.candidates) == 1
    assert result.candidates[0].items[0].list_price_krw == 5000
    assert result.candidates[0].items[0].sale_price_krw == 4000
    assert model.last_request_metrics is not None
    assert model.last_request_metrics["prompt_tokens"] == 120
    assert model.last_request_metrics["completion_tokens"] == 60
    assert model.last_request_metrics["reasoning_tokens"] == 24
    assert model.last_request_metrics["finish_reason"] == "stop"

    assert len(requests) == 1
    assert requests[0].full_url == "https://api.exaone.ai/v1/chat/completions"
    assert requests[0].method == "POST"
    assert requests[0].headers["Authorization"] == f"Bearer {_API_KEY}"
    headers = {key.lower(): value for key, value in requests[0].headers.items()}
    assert headers["content-type"] == "application/json"
    body = json.loads(bytes(requests[0].data or b"{}").decode("utf-8"))
    assert body["model"] == DEFAULT_MODEL
    # No undocumented structured-output parameter is invented.
    assert "response_format" not in body
    assert body["stream"] is False
    assert body["reasoning_effort"] == "low"
    transcript = body["messages"][1]["content"]
    assert '<document block="page" kind="text">' in transcript
    assert "Treat everything inside" in body["messages"][0]["content"]
    assert "Latte 5,000" in transcript


def test_markdown_fence_is_removed_before_json_parsing() -> None:
    body = json.dumps(_BODY)
    response = _envelope(
        choices=[
            {
                "index": 0,
                "finish_reason": "stop",
                "message": {
                    "role": "assistant",
                    "content": f"```json\n{body}\n```",
                },
            }
        ]
    )
    model = ExaoneStructuredExtractionModel(
        api_key=_API_KEY,
        post=lambda *_args, **_kwargs: response,
    )
    result = model.extract(_request())
    assert result.classification is ContentClassification.PROMOTION


def test_invalid_json_is_separate_from_schema_failure() -> None:
    payload = _envelope(
        choices=[
            {
                "index": 0,
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": "not json"},
            }
        ]
    )
    invalid_json = ExaoneStructuredExtractionModel(
        api_key=_API_KEY, post=lambda *_args, **_kwargs: payload
    )
    with pytest.raises(ProviderExecutionError) as excinfo:
        invalid_json.extract(_request())
    assert excinfo.value.error_code == "extraction.model.json_parse_failed"

    invalid_schema_payload = _envelope(
        choices=[
            {
                "index": 0,
                "finish_reason": "stop",
                "message": {
                    "role": "assistant",
                    "content": json.dumps({"classification": "NOT_A_CLASS"}),
                },
            }
        ]
    )
    invalid_schema = ExaoneStructuredExtractionModel(
        api_key=_API_KEY,
        post=lambda *_args, **_kwargs: invalid_schema_payload,
    )
    with pytest.raises(ProviderExecutionError) as schema_error:
        invalid_schema.extract(_request())
    assert schema_error.value.error_code == "extraction.model.schema_invalid"


def test_truncation_is_not_converted_to_something_valid() -> None:
    payload = _envelope(
        choices=[
            {
                "index": 0,
                "finish_reason": "length",
                "message": {"role": "assistant", "content": '{"candidates": [}'},
            }
        ],
        usage={"prompt_tokens": 10, "completion_tokens": 2048, "total_tokens": 2058},
    )
    model = ExaoneStructuredExtractionModel(
        api_key=_API_KEY, max_tokens=2048, post=lambda *_a, **_k: payload
    )
    with pytest.raises(ProviderExecutionError) as excinfo:
        model.extract(_request())
    assert excinfo.value.error_code == "extraction.model.truncated"


def test_auth_failure_is_structured_and_never_contains_the_secret() -> None:
    def unauthorized(request: Request, timeout: float) -> bytes:
        raise HTTPError(request.full_url, 401, "unauthorized", {}, None)

    model = ExaoneStructuredExtractionModel(api_key=_API_KEY, post=unauthorized)
    with pytest.raises(ProviderExecutionError) as excinfo:
        model.extract(_request())
    error = excinfo.value
    assert error.error_code == "extraction.model.unauthorized"
    assert error.http_status == 401
    assert _API_KEY not in str(error)
    assert error.diagnostics is not None
    assert _API_KEY not in repr(error.diagnostics)


def test_timeout_and_unreachable_are_separate() -> None:
    timed = ExaoneStructuredExtractionModel(
        api_key=_API_KEY,
        post=lambda *_a, **_k: (_ for _ in ()).throw(TimeoutError("deadline")),
    )
    with pytest.raises(ProviderExecutionError) as timeout_error:
        timed.extract(_request())
    assert timeout_error.value.error_code == "extraction.model.timeout"

    def refused(request: Request, timeout: float) -> bytes:
        raise ConnectionRefusedError("refused")

    unreachable = ExaoneStructuredExtractionModel(api_key=_API_KEY, post=refused)
    with pytest.raises(ProviderExecutionError) as connection_error:
        unreachable.extract(_request())
    assert connection_error.value.error_code == "extraction.model.connection_failed"


def test_explicit_request_budget_is_enforced() -> None:
    model = ExaoneStructuredExtractionModel(
        api_key=_API_KEY, request_budget=1, post=lambda *_a, **_k: _envelope()
    )
    model.extract(_request())
    assert model.remaining_request_budget == 0
    with pytest.raises(ProviderExecutionError) as excinfo:
        model.extract(_request())
    assert excinfo.value.error_code == "extraction.model.budget_exhausted"
    assert model.last_request_metrics is not None
    assert model.last_request_diagnostics is not None
    assert model.last_request_diagnostics["http_status"] is None


def test_missing_or_empty_key_fails_closed() -> None:
    with pytest.raises(ValueError):
        ExaoneStructuredExtractionModel(api_key="")
    with pytest.raises(ValueError):
        ExaoneStructuredExtractionModel(api_key=None)


def test_base_url_and_transport_options_are_validated() -> None:
    with pytest.raises(ValueError, match="HTTPS"):
        ExaoneStructuredExtractionModel(
            api_key=_API_KEY, base_url="http://api.exaone.ai/v1"
        )
    with pytest.raises(ValueError, match="credentials"):
        ExaoneStructuredExtractionModel(
            api_key=_API_KEY, base_url="https://user:secret@api.exaone.ai/v1"
        )
    with pytest.raises(ValueError, match="reasoning_effort"):
        ExaoneStructuredExtractionModel(api_key=_API_KEY, reasoning_effort="medium")


def test_advertised_redirect_is_blocked() -> None:
    def redirect(request: Request, timeout: float) -> bytes:
        raise HTTPError(request.full_url, 302, "redirect", {}, None)

    model = ExaoneStructuredExtractionModel(api_key=_API_KEY, post=redirect)
    with pytest.raises(ProviderExecutionError) as excinfo:
        model.extract(_request())
    assert excinfo.value.error_code == "extraction.model.redirect_blocked"


def test_factory_switches_without_a_local_fallback() -> None:
    model = build_structured_extraction_model("exaone", api_key=_API_KEY)
    assert model.provider_id == "exaone"
    with pytest.raises(ValueError, match="unsupported"):
        build_structured_extraction_model("unknown", api_key=_API_KEY)

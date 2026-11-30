"""DB-free tests for the 소상공인시장진흥공단 place adapter (P2-STORE-05 §8).

All network access is replaced by an injected transport (no socket is opened).
The response shape exercised here is the *synthetic fixture shape* the adapter
implements; the live response contract remains guide-verification (§11) — a
shape mismatch must surface as response_schema_invalid, never a guessed remap.
"""

from __future__ import annotations

import json
import urllib.error
from collections.abc import Callable, Mapping

import pytest

from app.discovery import (
    Coordinate,
    DataUseRights,
    ProviderExecutionError,
    ProviderSearchRequest,
    SemasPlaceProvider,
)
from app.discovery.providers import PlaceSearchProvider

CENTER = (37.4979, 127.0983)
KEY = "TEST-KEY-NOT-REAL"


def _record(
    external_id: str = "BIZ-1",
    name: str = "합성상점",
    lon: object = 127.0983,
    lat: object = 37.4979,
    **extra: object,
) -> dict[str, object]:
    record: dict[str, object] = {
        "bizesId": external_id,
        "bizesNm": name,
        "lon": lon,
        "lat": lat,
    }
    record.update(extra)
    return record


def _payload(items: object = None, **meta: object) -> dict[str, object]:
    payload: dict[str, object] = {"items": [] if items is None else items}
    payload.update(meta)
    return payload


class _Transport:
    """Scripted transport: records calls, returns or raises per responder."""

    def __init__(
        self, responder: Callable[[str, Mapping[str, str], float], object]
    ) -> None:
        self._responder = responder
        self.calls: list[tuple[str, dict[str, str], float]] = []

    def __call__(self, url: str, params: Mapping[str, str], timeout: float) -> object:
        self.calls.append((url, dict(params), timeout))
        return self._responder(url, params, timeout)


def _ok(payload: object) -> _Transport:
    return _Transport(lambda url, params, timeout: payload)


def _request() -> ProviderSearchRequest:
    return ProviderSearchRequest(
        center=Coordinate(latitude=CENTER[0], longitude=CENTER[1]), radius_m=800
    )


def _request_with_token(token: str) -> ProviderSearchRequest:
    return _request().model_copy(update={"page_token": token})


class TestParsing:
    def test_parses_record_and_maps_fields(self) -> None:
        transport = _ok(_payload([_record()], pageNo=1, numOfRows=1000, totalCount=1))
        provider = SemasPlaceProvider(transport=transport)
        page = provider.search(_request())
        assert page.provider_id == "semas"
        assert page.contract_version
        assert len(page.places) == 1
        place = page.places[0]
        assert place.provider_id == "semas"
        assert place.external_id == "BIZ-1"
        assert place.display_name == "합성상점"
        assert place.latitude == pytest.approx(37.4979)
        assert place.longitude == pytest.approx(127.0983)
        assert page.next_page_token is None

    def test_category_mapping_is_config_not_guess(self) -> None:
        transport = _ok(_payload([_record(category="CAF-1")]))
        provider = SemasPlaceProvider(
            transport=transport, category_mapping={"CAF-1": "카페"}
        )
        page = provider.search(_request())
        assert page.places[0].category == "카페"
        plain = SemasPlaceProvider(transport=transport)
        assert plain.search(_request()).places[0].category is None

    def test_request_shape_center_radius_and_page(self) -> None:
        transport = _ok(_payload([_record()], totalCount=2500))
        provider = SemasPlaceProvider(transport=transport)
        provider.search(_request().model_copy(update={"page_token": "2"}))
        url, params, timeout = transport.calls[0]
        assert url.startswith("https://apis.data.go.kr/B553077/api/open/sdsc2/")
        assert url.endswith("/storeListInRadius")
        assert params["cx"] == "127.0983"
        assert params["cy"] == "37.4979"
        assert params["radius"] == "800"
        assert params["pageNo"] == "2"
        assert params["numOfRows"] == "1000"
        assert params["type"] == "json"
        assert timeout > 0

    def test_next_page_token_follows_total_count(self) -> None:
        full = _ok(_payload([_record(f"B{i}") for i in range(1000)], totalCount=1500))
        provider = SemasPlaceProvider(transport=full)
        assert provider.search(_request()).next_page_token == "2"
        short = _ok(_payload([_record()], totalCount=1500))
        # a short page is treated as the last page even when totalCount implies
        # more (totalCount semantics are not fully verified — no anomaly raise)
        assert (
            SemasPlaceProvider(transport=short).search(_request()).next_page_token
            is None
        )
        # totalCount unknown: full page implies more; short page ends
        unknown = _ok(_payload([_record()]))
        assert (
            SemasPlaceProvider(transport=unknown).search(_request()).next_page_token
            is None
        )
        unknown_full = _ok(_payload([_record(f"B{i}") for i in range(1000)]))
        assert (
            SemasPlaceProvider(transport=unknown_full)
            .search(_request())
            .next_page_token
            == "2"
        )


class TestSchemaErrors:
    @pytest.mark.parametrize(
        "payload",
        [
            "not-a-mapping",
            {},
            {"items": "nope"},
            {"items": [42]},
            {"items": [{"bizesNm": "x", "lon": 1, "lat": 2}]},  # no bizesId
            {"items": [_record(name="  ")]},  # blank name
            {"items": [_record(lon=None)]},
            {"items": [_record(lat="not-a-number")]},
            {"items": [_record(lat=True)]},
            {"items": [_record(lat="nan")]},
            {"items": [_record(lat=91.0)]},
            {"items": [_record(lon=float("inf"))]},
        ],
    )
    def test_bad_payloads_raise_schema_invalid(self, payload: object) -> None:
        provider = SemasPlaceProvider(transport=_ok(payload))
        with pytest.raises(ProviderExecutionError) as excinfo:
            provider.search(_request())
        assert excinfo.value.error_code == "response_schema_invalid"
        assert excinfo.value.retryable is False

    def test_minimal_record_without_meta_parses(self) -> None:
        provider = SemasPlaceProvider(transport=_ok({"items": [_record()]}))
        page = provider.search(_request())
        assert page.places[0].external_id == "BIZ-1"
        assert page.next_page_token is None

    def test_total_count_zero_with_records_is_invalid(self) -> None:
        provider = SemasPlaceProvider(
            transport=_ok(_payload([_record()], totalCount=0))
        )
        with pytest.raises(ProviderExecutionError) as excinfo:
            provider.search(_request())
        assert excinfo.value.error_code == "response_schema_invalid"

    def test_more_rows_than_page_size_is_invalid(self) -> None:
        provider = SemasPlaceProvider(
            transport=_ok(
                _payload(
                    [_record(f"B{i}") for i in range(1001)],
                    numOfRows=1000,
                    totalCount=2000,
                )
            )
        )
        with pytest.raises(ProviderExecutionError) as excinfo:
            provider.search(_request())
        assert excinfo.value.error_code == "response_schema_invalid"

    def test_page_past_total_is_invalid(self) -> None:
        provider = SemasPlaceProvider(
            transport=_ok(
                _payload([_record()], pageNo=2, numOfRows=1000, totalCount=10)
            )
        )
        with pytest.raises(ProviderExecutionError) as excinfo:
            provider.search(_request().model_copy(update={"page_token": "2"}))
        assert excinfo.value.error_code == "response_schema_invalid"

    @pytest.mark.parametrize("token", ["abc", "0", "-1", "1.5"])
    def test_invalid_page_token(self, token: str) -> None:
        provider = SemasPlaceProvider(transport=_ok(_payload([_record()])))
        with pytest.raises(ProviderExecutionError) as excinfo:
            provider.search(_request().model_copy(update={"page_token": token}))
        assert excinfo.value.error_code == "page_token.invalid"


class TestTransportErrors:
    def test_json_decode_error_code(self) -> None:
        def responder(url: str, params: Mapping[str, str], timeout: float) -> object:
            raise json.JSONDecodeError("bad", "doc", 0)

        provider = SemasPlaceProvider(transport=_Transport(responder))
        with pytest.raises(ProviderExecutionError) as excinfo:
            provider.search(_request())
        assert excinfo.value.error_code == "response.json_invalid"
        assert excinfo.value.retryable is False

    def test_http_status_mapping(self) -> None:
        cases = [
            (429, "http.too_many_requests", True),
            (503, "http.server_error", True),
            (404, "http.client_error", False),
        ]
        for status, code, retryable in cases:

            def responder(
                url: str,
                params: Mapping[str, str],
                timeout: float,
                _status: int = status,
            ) -> object:
                raise urllib.error.HTTPError(url, _status, "boom", None, None)

            provider = SemasPlaceProvider(transport=_Transport(responder))
            with pytest.raises(ProviderExecutionError) as excinfo:
                provider.search(_request())
            assert excinfo.value.error_code == code
            assert excinfo.value.retryable is retryable

    def test_timeout_is_retryable_and_counted(self) -> None:
        def responder(url: str, params: Mapping[str, str], timeout: float) -> object:
            raise TimeoutError("timed out")

        provider = SemasPlaceProvider(transport=_Transport(responder))
        with pytest.raises(ProviderExecutionError) as excinfo:
            provider.search(_request())
        assert excinfo.value.error_code == "http.timeout"
        assert excinfo.value.retryable is True
        assert provider.http_attempts == ("http.timeout",)

    def test_retry_limit_and_attempt_accounting(self) -> None:
        attempts = {"count": 0}

        def responder(
            url: str, params: Mapping[str, str], timeout: float
        ) -> dict[str, object]:
            attempts["count"] += 1
            if attempts["count"] < 3:
                raise urllib.error.URLError("down")
            return _payload([_record()], totalCount=1)

        provider = SemasPlaceProvider(transport=_Transport(responder), max_retries=2)
        page = provider.search(_request())
        assert page.places[0].external_id == "BIZ-1"
        assert attempts["count"] == 3
        assert provider.http_attempts == (
            "transport.error",
            "transport.error",
            "http.ok",
        )

    def test_non_retryable_stops_immediately(self) -> None:
        calls = {"count": 0}

        def responder(url: str, params: Mapping[str, str], timeout: float) -> object:
            calls["count"] += 1
            raise json.JSONDecodeError("bad", "doc", 0)

        provider = SemasPlaceProvider(transport=_Transport(responder), max_retries=5)
        with pytest.raises(ProviderExecutionError):
            provider.search(_request())
        assert calls["count"] == 1

    def test_retry_default_is_zero(self) -> None:
        calls = {"count": 0}

        def responder(
            url: str, params: Mapping[str, str], timeout: float
        ) -> dict[str, object]:
            calls["count"] += 1
            raise urllib.error.URLError("down")

        provider = SemasPlaceProvider(transport=_Transport(responder))
        with pytest.raises(ProviderExecutionError):
            provider.search(_request())
        assert calls["count"] == 1


class TestAuth:
    def test_missing_key_on_real_path_fails_structured(self) -> None:
        provider = SemasPlaceProvider()
        with pytest.raises(ProviderExecutionError) as excinfo:
            provider.search(_request())
        assert excinfo.value.error_code == "auth.not_configured"
        assert "key" not in provider.http_attempts

    def test_env_var_name_and_resolution(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("SEMAS_SERVICE_KEY", KEY)
        transport = _ok(_payload([_record()], totalCount=1))
        provider = SemasPlaceProvider(transport=transport)
        provider.search(_request())
        assert transport.calls[0][1]["serviceKey"] == KEY
        assert provider.http_attempts == ("http.ok",)

    def test_key_never_leaks_into_errors_or_attempts(self) -> None:
        secret = "SUPERSECRETKEYVALUE"

        def responder(url: str, params: Mapping[str, str], timeout: float) -> object:
            raise RuntimeError(f"upstream echoed {secret}")

        provider = SemasPlaceProvider(
            transport=_Transport(responder), service_key=secret
        )
        with pytest.raises(ProviderExecutionError) as excinfo:
            provider.search(_request())
        assert secret not in str(excinfo.value)
        assert secret not in repr(excinfo.value)
        assert secret not in repr(provider.http_attempts)
        assert provider.http_attempts == ("transport.error",)

    def test_unset_env_resolves_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("SEMAS_SERVICE_KEY", raising=False)
        assert SemasPlaceProvider().resolve_service_key() is None


class TestConstruction:
    @pytest.mark.parametrize(
        "kwargs", [{"page_size": 0}, {"timeout_seconds": 0}, {"max_retries": -1}]
    )
    def test_invalid_numeric_settings(self, kwargs: dict[str, object]) -> None:
        with pytest.raises(ValueError):
            SemasPlaceProvider(**kwargs)  # type: ignore[arg-type]

    def test_contract_version_drift_rejected(self) -> None:
        with pytest.raises(ValueError):
            SemasPlaceProvider(contract_version="2.0.0")

    def test_satisfies_provider_protocol(self) -> None:
        assert isinstance(SemasPlaceProvider(), PlaceSearchProvider)

    def test_default_rights_are_unknown(self) -> None:
        assert SemasPlaceProvider().data_use is DataUseRights.UNKNOWN

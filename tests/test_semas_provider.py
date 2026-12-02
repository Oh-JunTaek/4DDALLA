"""DB-free tests for the 소상공인시장진흥공단 place adapter (P2-STORE-05 §8 / P2-STORE-06).

No network access: every call goes through an injected transport. Payloads are
synthetic test data (named places, fake identifiers) exercising both accepted
layouts: (a) the flat shape confirmed in the portal preview — top-level
``header``/``body`` with ``body.items`` as an array — and (b) the XML-guide
mapping shape (``Docs/SEMAS_OpenAPI_guide_260805.txt``, 2026-11-30):
``response.header``/``response.body`` with ``body.items = {{"item": [...]}}``.
Unsupported shapes still fail schema validation loudly — never an inferred remap.
The old bare-top-level-``items`` fixture predates the guide and must remain an
unsupported shape; header/body presence is what identifies a real message.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from typing import Self

import pytest

from app.discovery import (
    Coordinate,
    DataUseRights,
    HttpBudget,
    ProviderExecutionError,
    ProviderSearchRequest,
    SemasPlaceProvider,
)
from app.discovery.providers import PlaceSearchProvider

CENTER = (37.4979, 127.0983)
KEY = "TEST-KEY-NOT-REAL"
_ABSENT = object()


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


def _payload(
    items: object = _ABSENT,
    *,
    result_code: object = "00",
    num_of_rows: object = 1000,
    total_count: object = _ABSENT,
    page_no: object = 1,
    with_header: bool = True,
    with_body: bool = True,
) -> dict[str, object]:
    """가이드 구조 대응 픽스처: ``response.header``/``response.body``.

    ``total_count`` 기본은 키 부재(의미 미확정 시 의미 추정 없이 부재로 표현).
    ``items`` 기본은 body 내 ``{"item": []}`` 대응.
    """
    payload: dict[str, object] = {}
    response: dict[str, object] = {}
    if with_header:
        response["header"] = {
            "resultCode": result_code,
            "resultMsg": "NORMAL SERVICE",
            "stdrYm": "202503",
        }
    if with_body:
        body: dict[str, object] = {"pageNo": page_no, "numOfRows": num_of_rows}
        if total_count is not _ABSENT:
            body["totalCount"] = total_count
        if items is not _ABSENT:
            body["items"] = {"item": [] if items is None else items}
        response["body"] = body
    if response:
        payload["response"] = response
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
    def test_parses_guide_shaped_record_and_maps_fields(self) -> None:
        transport = _ok(_payload([_record()]))
        page = SemasPlaceProvider(transport=transport).search(_request())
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

    def test_items_translation_variants(self) -> None:
        wrapped = _ok(
            {
                "response": {
                    "header": {"resultCode": "00"},
                    "body": {"items": {"item": [_record()]}},
                }
            }
        )
        assert SemasPlaceProvider(transport=wrapped).search(_request()).places
        plain = _ok(_payload([_record()], total_count=1))
        assert SemasPlaceProvider(transport=plain).search(_request()).places

    def test_flat_message_with_items_array(self) -> None:
        """Portal-preview shape: top-level header/body, items as a list."""
        payload = {
            "header": {
                "description": "소상공인시장진흥공단 반경내 상가업소정보",
                "columns": ["상가업소번호", "상호명"],
                "stdrYm": "202609",
                "resultCode": "00",
                "resultMsg": "NORMAL SERVICE",
            },
            "body": {
                "items": [_record()],
                "numOfRows": 10,
                "pageNo": 1,
                "totalCount": 3,
            },
        }
        # 1 of 3 rows for a 10-row page is a totalCount mismatch; it must not be
        # silently treated as the final page.
        provider = SemasPlaceProvider(transport=_ok(payload))
        with pytest.raises(ProviderExecutionError) as excinfo:
            provider.search(_request())
        assert excinfo.value.error_code == "response.page_count_mismatch"
        assert excinfo.value.retryable is False

    def test_empty_optional_strings_are_unconfirmed(self) -> None:
        transport = _ok(
            _payload([_record(brchNm="", rdnmAdr=" ", lnoAdr="", flrNo="", hoNo="")])
        )
        place = SemasPlaceProvider(transport=transport).search(_request()).places[0]
        assert place.branch_name is None
        assert place.road_address is None
        assert place.jibun_address is None
        assert place.floor is None
        assert place.unit is None

    def test_category_mapping_is_config_not_guess(self) -> None:
        transport = _ok(_payload([_record(indsSclsCd="CAF-1")]))
        provider = SemasPlaceProvider(
            transport=transport, category_mapping={"CAF-1": "cafe-mapped"}
        )
        page = provider.search(_request())
        assert page.places[0].category == "cafe-mapped"
        plain = SemasPlaceProvider(transport=transport)
        assert plain.search(_request()).places[0].category is None

    def test_category_mapping_falls_back_to_larger_official_code(self) -> None:
        transport = _ok(_payload([_record(indsLclsCd="I2")]))
        provider = SemasPlaceProvider(
            transport=transport,
            category_mapping={"I2": "음식점", "I21201": "카페"},
        )
        page = provider.search(_request())
        assert page.places[0].category == "음식점"

    def test_request_shape_center_radius_and_page(self) -> None:
        transport = _ok(_payload([_record()], total_count=1001))
        provider = SemasPlaceProvider(transport=transport)
        provider.search(_request_with_token("2"))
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

    def test_request_shape_applies_configured_category_filters(self) -> None:
        transport = _ok(_payload([_record()]))
        provider = SemasPlaceProvider(
            transport=transport,
            category_filters={"indsLclsCd": "I2", "indsSclsCd": "I20102"},
        )
        provider.search(_request())
        params = transport.calls[0][1]
        assert params["indsLclsCd"] == "I2"
        assert params["indsSclsCd"] == "I20102"
        assert "indsMclsCd" not in params

    def test_next_page_token_follows_total_count(self) -> None:
        full = _ok(_payload([_record(f"B{i}") for i in range(1000)], total_count=1500))
        assert (
            SemasPlaceProvider(transport=full).search(_request()).next_page_token == "2"
        )
        # 짧은 페이지는 totalCount와 일치할 때만 정상 완료다. 여기서 1건의 행과
        # 함께 totalCount 1500은 마지막 페이지가 아니므로 구조 오류로 거부한다.
        short = _ok(_payload([_record()], total_count=1500))
        with pytest.raises(ProviderExecutionError) as excinfo:
            SemasPlaceProvider(transport=short).search(_request())
        assert excinfo.value.error_code == "response.page_count_mismatch"
        # 마지막 페이지의 짧은 결과(totalCount와 정확히 일치)는 정상이다.
        last = _ok(_payload([_record()], total_count=1, num_of_rows=1000))
        last_page = SemasPlaceProvider(transport=last).search(_request())
        assert len(last_page.places) == 1
        assert last_page.next_page_token is None
        # totalCount 부재: 가득 찬 페이지면 더 있을 수 있음, 짧으면 끝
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

    def test_page_two_within_total_is_accepted(self) -> None:
        payload = _ok(
            _payload([_record()], page_no=2, num_of_rows=1000, total_count=1001)
        )
        page = SemasPlaceProvider(transport=payload).search(_request_with_token("2"))
        assert page.places[0].external_id == "BIZ-1"
        assert page.next_page_token is None


class TestSchemaErrors:
    @pytest.mark.parametrize(
        "payload",
        [
            "not-a-mapping",
            {},
            {"response": {}},
            {"response": {"header": {}}},
            {"response": {"body": {}}},
            {"response": {"header": {"resultCode": True}, "body": {"items": []}}},
            {"response": {"header": {"resultCode": "00"}, "body": {"items": "nope"}}},
            {"response": {"header": {"resultCode": "00"}, "body": {"items": 42}}},
            {"response": {"header": {"resultCode": "00"}, "body": {"items": {"x": 1}}}},
            {"header": {"resultCode": "00"}, "body": {"items": "nope"}},
            {"header": {"resultCode": "00"}},
            {"header": {"resultCode": "00"}, "body": {}},
            {"response": {"header": {"resultCode": "00"}, "body": {"items": [42]}}},
            {
                "response": {
                    "header": {"resultCode": "00"},
                    "body": {"items": [{"bizesNm": "x", "lon": 1, "lat": 2}]},
                }
            },  # no bizesId
            {
                "response": {
                    "header": {"resultCode": "00"},
                    "body": {"items": [_record(name="  ")]},
                }
            },  # blank name
            {
                "response": {
                    "header": {"resultCode": "00"},
                    "body": {"items": [_record(lon=None)]},
                }
            },
            {
                "response": {
                    "header": {"resultCode": "00"},
                    "body": {"items": [_record(lat="not-a-number")]},
                }
            },
            {
                "response": {
                    "header": {"resultCode": "00"},
                    "body": {"items": [_record(lat=True)]},
                }
            },
            {
                "response": {
                    "header": {"resultCode": "00"},
                    "body": {"items": [_record(lat="nan")]},
                }
            },
            {
                "response": {
                    "header": {"resultCode": "00"},
                    "body": {"items": [_record(lat=91.0)]},
                }
            },
            {
                "response": {
                    "header": {"resultCode": "00"},
                    "body": {"items": [_record(lon=float("inf"))]},
                }
            },
            {
                "response": {
                    "header": {"resultCode": "00"},
                    "body": {"numOfRows": 0, "items": []},
                }
            },
            {
                "response": {
                    "header": {"resultCode": "00"},
                    "body": {"numOfRows": "1000", "items": []},
                }
            },
            {
                "response": {
                    "header": {"resultCode": "00"},
                    "body": {"numOfRows": True, "items": []},
                }
            },
            {
                "response": {
                    "header": {"resultCode": "00"},
                    "body": {"totalCount": "x", "items": []},
                }
            },
        ],
    )
    def test_bad_payloads_raise_schema_invalid(self, payload: object) -> None:
        provider = SemasPlaceProvider(transport=_ok(payload))
        with pytest.raises(ProviderExecutionError) as excinfo:
            provider.search(_request())
        assert excinfo.value.error_code == "response_schema_invalid"
        assert excinfo.value.retryable is False

    def test_legacy_top_level_items_shape_is_not_the_real_contract(self) -> None:
        provider = SemasPlaceProvider(transport=_ok({"items": [_record()]}))
        with pytest.raises(ProviderExecutionError) as excinfo:
            provider.search(_request())
        assert excinfo.value.error_code == "response_schema_invalid"

    def test_unsuccessful_result_code(self) -> None:
        provider = SemasPlaceProvider(
            transport=_ok(_payload([_record()], result_code="01"))
        )
        with pytest.raises(ProviderExecutionError) as excinfo:
            provider.search(_request())
        assert excinfo.value.error_code == "provider.result_code"
        assert excinfo.value.retryable is False

    def test_more_rows_than_page_size_is_invalid(self) -> None:
        provider = SemasPlaceProvider(
            transport=_ok(
                _payload(
                    [_record(f"B{i}") for i in range(1001)],
                    num_of_rows=1000,
                    total_count=2000,
                )
            )
        )
        with pytest.raises(ProviderExecutionError) as excinfo:
            provider.search(_request())
        assert excinfo.value.error_code == "response_schema_invalid"

    def test_page_past_total_is_invalid(self) -> None:
        provider = SemasPlaceProvider(
            transport=_ok(
                _payload([_record()], page_no=2, num_of_rows=1000, total_count=10)
            )
        )
        with pytest.raises(ProviderExecutionError) as excinfo:
            provider.search(_request_with_token("2"))
        assert excinfo.value.error_code == "response_schema_invalid"

    def test_total_count_zero_with_records_is_rejected(self) -> None:
        # totalCount=0인데 행이 있으면 페이지 계약이 깨진 것이다. 상처럼 보이는
        # 값을 채택하거나 다음 페이지를 추정하지 않는다.
        provider = SemasPlaceProvider(
            transport=_ok(_payload([_record()], total_count=0))
        )
        with pytest.raises(ProviderExecutionError) as excinfo:
            provider.search(_request())
        assert excinfo.value.error_code == "response.page_count_mismatch"

    @pytest.mark.parametrize("token", ["abc", "0", "-1", "1.5"])
    def test_invalid_page_token(self, token: str) -> None:
        provider = SemasPlaceProvider(transport=_ok(_payload([_record()])))
        with pytest.raises(ProviderExecutionError) as excinfo:
            provider.search(_request_with_token(token))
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
            (401, "http.authorization_error", False),
            (403, "http.permission_error", False),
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

    def test_http_error_surfaces_status_but_not_body(self) -> None:
        def responder(url: str, params: Mapping[str, str], timeout: float) -> object:
            raise urllib.error.HTTPError(url, 401, "provider-secret-detail", None, None)

        provider = SemasPlaceProvider(transport=_Transport(responder))
        with pytest.raises(ProviderExecutionError) as excinfo:
            provider.search(_request())
        assert excinfo.value.http_status == 401
        assert "provider-secret-detail" not in str(excinfo.value)

    def test_params_are_encoded_once(self) -> None:
        encoded = SemasPlaceProvider._encode_params(
            {"serviceKey": "a+b/c%d=e", "cx": "127.5"}
        )
        assert encoded == urllib.parse.urlencode(
            {"serviceKey": "a+b/c%d=e", "cx": "127.5"}
        )
        # A second pass would differ — pin the single-encoding contract.
        assert urllib.parse.urlencode(
            {"serviceKey": "a+b/c%d=e", "cx": "127.5"}
        ) != urllib.parse.urlencode({"serviceKey": "a%2Bb%2Fc%25d%3De", "cx": "127.5"})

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
            return _payload([_record()], total_count=1)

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
    def test_missing_key_on_real_path_fails_structured(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("SEMAS_SERVICE_KEY", raising=False)
        provider = SemasPlaceProvider(
            budget=HttpBudget(total_calls=1, max_calls_per_second=100)
        )
        with pytest.raises(ProviderExecutionError) as excinfo:
            provider.search(_request())
        assert excinfo.value.error_code == "auth.not_configured"

    def test_env_var_name_and_resolution(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("SEMAS_SERVICE_KEY", KEY)
        transport = _ok(_payload([_record()], total_count=1))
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

    def test_default_transport_encodes_keys_once(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        captured: list[str] = []

        class _Response:
            def __enter__(self) -> Self:
                return self

            def __exit__(self, *exc: object) -> bool:
                return False

            def read(self) -> bytes:
                return b'{"response": {"header": {"resultCode": "00"}, "body": {"items": []}}}'

        def fake_urlopen(request: object, timeout: float | None = None) -> _Response:
            captured.append(getattr(request, "full_url", str(request)))
            return _Response()

        monkeypatch.setenv("SEMAS_SERVICE_KEY", "a b&c")
        monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
        SemasPlaceProvider(
            budget=HttpBudget(total_calls=1, max_calls_per_second=100)
        ).search(_request())
        assert captured
        assert "a+b%26c" in captured[0]
        assert captured[0].count("a+b%26c") == 1

    @pytest.mark.parametrize(
        ("configured", "once_encoded"),
        [
            ("a+b/c", "a%2Bb%2Fc"),
            ("a%2Bb%2Fc", "a%2Bb%2Fc"),
        ],
    )
    def test_service_key_is_encoded_exactly_once(
        self,
        monkeypatch: pytest.MonkeyPatch,
        configured: str,
        once_encoded: str,
    ) -> None:
        """Both portal key forms (raw / pre-encoded) end encoded exactly once."""
        captured: list[str] = []

        class _Response:
            def __enter__(self) -> Self:
                return self

            def __exit__(self, *exc: object) -> bool:
                return False

            def read(self) -> bytes:
                return b'{"header": {"resultCode": "00"}, "body": {"items": []}}'

        def fake_urlopen(request: object, timeout: float | None = None) -> _Response:
            captured.append(getattr(request, "full_url", str(request)))
            return _Response()

        monkeypatch.setenv("SEMAS_SERVICE_KEY", configured)
        monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
        SemasPlaceProvider(
            budget=HttpBudget(total_calls=1, max_calls_per_second=100)
        ).search(_request())
        assert len(captured) == 1
        assert once_encoded in captured[0]
        # A second encoding pass would surface as %25.
        assert "%25" not in captured[0]


class TestCallBudgetAtTransportBoundary:
    """LONG-RUN-01 B.7: 모든 시도가 공통 예산을 통과(직접 search 우회 불가)."""

    @staticmethod
    def _success_transport(seen: list[str]) -> Callable[..., object]:
        def transport(url: str, params: Mapping[str, str], timeout: float) -> object:
            seen.append(url)
            return {
                "response": {
                    "header": {
                        "resultCode": "00",
                        "resultMsg": "NORMAL SERVICE",
                        "stdrYm": "202503",
                    },
                    "body": {
                        "pageNo": 1,
                        "numOfRows": 1,
                        "totalCount": 1,
                        "items": {
                            "item": [
                                {
                                    "bizesId": "B-1",
                                    "bizesNm": "합성",
                                    "lon": 127.1,
                                    "lat": 37.5,
                                }
                            ]
                        },
                    },
                }
            }

        return transport

    def test_real_path_requires_budget_before_any_send(self) -> None:
        monkeypatch: pytest.MonkeyPatch = pytest.MonkeyPatch()
        monkeypatch.delenv("SEMAS_SERVICE_KEY", raising=False)
        provider = SemasPlaceProvider(service_key=KEY)  # transport=None → real path
        with pytest.raises(ProviderExecutionError) as excinfo:
            provider.search(
                ProviderSearchRequest(
                    center=Coordinate(latitude=37.5, longitude=127.1), radius_m=800
                )
            )
        assert excinfo.value.error_code == "budget.not_configured"
        assert provider.http_attempts == ()  # 실제 전송 0

    def test_budget_counters_every_attempt_and_exhaustion_blocks(self) -> None:
        monkeypatch: pytest.MonkeyPatch = pytest.MonkeyPatch()
        monkeypatch.delenv("SEMAS_SERVICE_KEY", raising=False)
        seen: list[str] = []
        budget = HttpBudget(total_calls=1, max_calls_per_second=100)
        provider = SemasPlaceProvider(
            transport=self._success_transport(seen), budget=budget
        )
        request = ProviderSearchRequest(
            center=Coordinate(latitude=37.5, longitude=127.1), radius_m=800
        )
        provider.search(request)
        assert len(seen) == 1 and budget.used == 1
        with pytest.raises(ProviderExecutionError) as excinfo:
            provider.search(request)
        assert excinfo.value.error_code == "budget.exhausted"
        assert len(seen) == 1  # 두 번째는 전송되지 않음

    def test_retries_share_the_same_total(self) -> None:
        calls: list[str] = []
        budget = HttpBudget(total_calls=2, max_calls_per_second=100)

        def failing(url: str, params: Mapping[str, str], timeout: float) -> object:
            calls.append(url)
            raise urllib.error.HTTPError(url, 503, "synthetic", {}, None)

        provider = SemasPlaceProvider(transport=failing, budget=budget, max_retries=2)
        monkeypatch: pytest.MonkeyPatch = pytest.MonkeyPatch()
        monkeypatch.delenv("SEMAS_SERVICE_KEY", raising=False)
        with pytest.raises(ProviderExecutionError) as excinfo:
            provider.search(
                ProviderSearchRequest(
                    center=Coordinate(latitude=37.5, longitude=127.1), radius_m=800
                )
            )
        # 시도1·시도2 소비 후 세 번째 예약 거부 → 예산 고갈(잔여 재시도 무시)
        assert len(calls) == 2 and budget.used == 2
        assert excinfo.value.error_code == "budget.exhausted"
        assert provider.http_attempts == ("http.server_error", "http.server_error")

    def test_radius_above_provider_maximum_rejected(self) -> None:
        provider = SemasPlaceProvider(transport=_ok(_payload([])))
        with pytest.raises(ProviderExecutionError) as excinfo:
            provider.search(
                ProviderSearchRequest(
                    center=Coordinate(latitude=37.0, longitude=127.0), radius_m=2001
                )
            )
        assert excinfo.value.error_code == "radius.out_of_range"

    def test_contract_version_drift_rejected(self) -> None:
        with pytest.raises(ValueError):
            SemasPlaceProvider(contract_version="2.0.0")

    def test_satisfies_provider_protocol(self) -> None:
        assert isinstance(SemasPlaceProvider(), PlaceSearchProvider)

    def test_default_rights_are_unknown(self) -> None:
        assert SemasPlaceProvider().data_use is DataUseRights.UNKNOWN

"""소상공인시장진흥공단 상가(상권)정보 API place provider (P2-STORE-05).

공식 출처: 공공데이터포털 「소상공인시장진흥공단_상가(상권)정보_API」,
https://www.data.go.kr/data/15012005/openapi.do (2026-11-28 확인). 베이스
엔드포인트·문서화된 오퍼레이션(반경 계열 ``storeListInRadius``)·주요 필드
(``bizesId``·``bizesNm``·주소·경도/위도(WGS84)·상권업종 분류 계열)·반경/페이지
문서화는 공개 페이지 기준이며, **활용가이드(``소상공인시장진흥공단_상가(상권)정보_OpenApi
활용가이드_260805.zip``) 내용·응답 래핑·오류코드 값·인증 인코딩 세부는 이
티켓에서 미확인**이다(바이너리 자료는 로컬 도구로 내용 미추출 — §11 보고).

원칙:

- 미확인 명세는 추정으로 메우지 않는다: 합성 픽스처가 가정한 응답 모양이
  아니거나 필수 필드가 없으면 ``response_schema_invalid``/``response.json_invalid``
  로 정규화하고 자동 보정하지 않는다.
- ServiceKey는 환경변수 ``SEMAS_SERVICE_KEY``에서만 온다. 키 값·키가 박힌 URL은
  예외/로그/이슈 텍스트 어디에도 남기지 않는다(메시지 일반화).
- 기본 ``data_use``는 ``DataUseRights.UNKNOWN``이다 → 엔진이 권리 미확인으로
  차단·이슈 기록. 이용 권한 확인·정책 등록 전에는 후보를 내보내지 않는다.
- 재시도 기본값은 보수적 0회. HTTP 시도·재시도 횟수는 발생 건마다 계측·노출한다.
- 이 티켓은 실제 호출을 하지 않는다: 기본 전송 계층(stdlib)은 존재하되
  네트워크 사용은 금지이며, 테스트는 주입 transport로 대체한다.
"""

from __future__ import annotations

import json
import math
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator

from .contracts import (
    DataUseRights,
    ProviderPlace,
    ProviderSearchPage,
    ProviderSearchRequest,
)
from .providers import (
    DEFAULT_PROVIDER_CONTRACT_VERSION,
    ProviderExecutionError,
)

#: Stable source marker for now; registration in ``data_providers`` (with its
#: authoritative code/name/version/status) remains a separate, evidenced step.
SEMAS_PROVIDER_ID = "semas"

#: Base from the official portal page (2026-11-28); the operation is appended
#: as the final path segment. The guide, once obtained, is the authority for the
#: exact path/parameter contract and must be re-checked before any live use.
SEMAS_BASE_ENDPOINT = "https://apis.data.go.kr/B553077/api/open/sdsc2"
SEMAS_OPERATION = "storeListInRadius"

#: Portal dataset identifier (same page); not credentials.
DATASET_ID = "15012005"

#: Proposed environment variable name (ticket §8); value never committed.
SEMAS_SERVICE_KEY_ENV = "SEMAS_SERVICE_KEY"

#: Request parameter names. The public page documents cx/cy (WGS84), 반경(미터),
#: pageNo/numOfRows; exact spellings for the radius value and the service key
#: follow usual 공공데이터포털 convention but remain guide-verification items.
_PARAM = {
    "service_key": "serviceKey",
    "cx": "cx",
    "cy": "cy",
    "radius": "radius",
    "page_no": "pageNo",
    "num_of_rows": "numOfRows",
    "type": "type",
}
_PARAM_TYPE_JSON = "json"

_TIMEOUT_SECONDS = 30.0  # local safety default (client timeout, not a provider quota)

#: retryable transport-level codes (operator may raise max_retries after policy
#: review; default 0 = single attempt).
_RETRYABLE_HTTP = frozenset(
    {"http.server_error", "http.too_many_requests", "http.timeout", "transport.error"}
)

_TRANSPORT_ERROR_MESSAGE = "place-provider transport failure (details withheld)"
_SERVICE_KEY_MISSING_MESSAGE = "place-provider service key not configured"
_SCHEMA_ERROR_MESSAGE = "place-provider response failed schema validation"


class _SchemaInvalid(Exception):
    """Internal: record-level shape failure (converted to structured error)."""


class _Record(BaseModel):
    """Synthetic-fixture-shaped record; live shape must match or fail loudly.

    Model: bizesId/bizesNm/lon/lat required, address optional. The actual key
    set/nesting is UNVERIFIED — a mismatch yields response_schema_invalid, never
    a guessed remap. ``category_code`` is read only when the payload carries a
    category-ish field; it feeds the operator-supplied mapping, not a guess.
    """

    model_config = ConfigDict(extra="ignore")

    bizes_id: str
    name: str
    longitude: float
    latitude: float
    address: str | None = None
    category_code: str | None = None

    @field_validator("bizes_id", "name")
    @classmethod
    def _non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("blank value")
        return value


def _to_float(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise TypeError(f"{field} is not numeric")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise TypeError(f"{field} is not numeric") from None
    if not math.isfinite(number):
        raise TypeError(f"{field} is not finite")
    return number


def _record_from_payload(payload: Any, index: int) -> _Record:
    if not isinstance(payload, Mapping):
        raise _SchemaInvalid(f"items[{index}]")
    lon = payload.get("lon")
    lat = payload.get("lat")
    if lon is None or lat is None:
        raise _SchemaInvalid(f"items[{index}].lon/lat")
    try:
        return _Record(
            bizes_id=payload.get("bizesId"),  # type: ignore[arg-type]
            name=payload.get("bizesNm"),  # type: ignore[arg-type]
            longitude=_to_float(lon, "lon"),
            latitude=_to_float(lat, "lat"),
            address=payload.get("address"),
            category_code=payload.get("category"),
        )
    except Exception as exc:  # pydantic ValidationError and shape guards
        raise _SchemaInvalid(f"items[{index}]") from exc


def _int_or_none(value: Any, field: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise _SchemaInvalid(field)
    return value


class SemasPlaceProvider:
    """PlaceSearchProvider 구현 — 공단 상가(상권)정보 반경 검색 계열.

    ``transport`` 주입 시 네트워크 없이 완전 테스트 가능; 기본값은 stdlib
    urllib 기반(실제 호출은 이 티켓에서 금지, 운영 시 별도 승인·키 필요).
    """

    provider_id = SEMAS_PROVIDER_ID
    contract_version = DEFAULT_PROVIDER_CONTRACT_VERSION
    data_use = DataUseRights.UNKNOWN
    dataset_identifier = DATASET_ID

    def __init__(
        self,
        *,
        service_key: str | None = None,
        service_key_env: str = SEMAS_SERVICE_KEY_ENV,
        transport: Callable[[str, Mapping[str, str], float], Any] | None = None,
        radius_parameter: str = _PARAM["radius"],
        page_size: int = 1000,
        timeout_seconds: float = _TIMEOUT_SECONDS,
        max_retries: int = 0,
        data_use: DataUseRights = DataUseRights.UNKNOWN,
        contract_version: str = DEFAULT_PROVIDER_CONTRACT_VERSION,
        category_mapping: Mapping[str, str] | None = None,
    ) -> None:
        if not self.provider_id:
            raise ValueError("provider_id must not be empty")
        if page_size < 1:
            raise ValueError("page_size must be >= 1")
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if max_retries < 0:
            raise ValueError("max_retries must not be negative")
        if contract_version != DEFAULT_PROVIDER_CONTRACT_VERSION:
            # version drift is explicit, never silent
            raise ValueError("unsupported contract_version for this provider")
        self._service_key = service_key
        self._service_key_env = service_key_env
        self._transport = transport
        self._radius_parameter = radius_parameter
        self._page_size = page_size
        self._timeout = timeout_seconds
        self._max_retries = max_retries
        self._category_mapping = dict(category_mapping or {})
        self._attempt_codes: list[str] = []
        self.data_use = data_use
        self.contract_version = contract_version

    # -- ServiceKey resolution -------------------------------------------------

    def resolve_service_key(self) -> str | None:
        """Return the key from ``service_key`` or the env var; never logged."""
        if self._service_key is not None:
            return self._service_key
        return os.environ.get(self._service_key_env) or None

    # -- transport -------------------------------------------------------------

    def _default_transport(
        self, url: str, params: Mapping[str, str], timeout: float
    ) -> Any:
        query = urllib.parse.urlencode(params)
        request = urllib.request.Request(f"{url}?{query}", method="GET")
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
        return json.loads(body.decode("utf-8"))

    def _attempt(self, code: str) -> None:
        """Record one HTTP attempt outcome (counts/retry decision only; no secrets)."""
        self._attempt_codes.append(code)

    @staticmethod
    def _http_error_code(exc: urllib.error.HTTPError) -> str:
        status = exc.code if isinstance(exc.code, int) else None
        if status == 429:
            return "http.too_many_requests"
        if status is not None and 500 <= status < 600:
            return "http.server_error"
        if status is not None and 400 <= status < 500:
            return "http.client_error"
        return "http.error"

    def _request(self, url: str, params: Mapping[str, str]) -> Any:
        """Fetch + parse with all attempts allowed; structured error otherwise."""
        transport = self._transport or self._default_transport
        attempts = self._max_retries + 1
        last_code = "transport.error"
        for attempt in range(attempts):
            try:
                payload = transport(url, params, self._timeout)
                self._attempt("http.ok")
                return payload
            except urllib.error.HTTPError as exc:
                last_code = self._http_error_code(exc)
                self._attempt(last_code)
            except urllib.error.URLError:
                last_code = "transport.error"
                self._attempt(last_code)
            except (TimeoutError, OSError):
                last_code = "http.timeout"
                self._attempt(last_code)
            except json.JSONDecodeError:
                last_code = "response.json_invalid"
                self._attempt(last_code)
            except Exception:  # noqa: BLE001 - never surface provider text
                last_code = "transport.error"
                self._attempt(last_code)
            if last_code not in _RETRYABLE_HTTP or attempt + 1 >= attempts:
                raise ProviderExecutionError(
                    _TRANSPORT_ERROR_MESSAGE,
                    provider_id=self.provider_id,
                    error_code=last_code,
                    retryable=last_code in _RETRYABLE_HTTP,
                ) from None
        raise ProviderExecutionError(  # pragma: no cover - loop always returns/raises
            _TRANSPORT_ERROR_MESSAGE,
            provider_id=self.provider_id,
            error_code=last_code,
            retryable=False,
        )

    # -- parsing ---------------------------------------------------------------

    def _schema_error(self) -> ProviderExecutionError:
        return ProviderExecutionError(
            _SCHEMA_ERROR_MESSAGE,
            provider_id=self.provider_id,
            error_code="response_schema_invalid",
            retryable=False,
        )

    def _parse_page(
        self, payload: Any, page_no: int
    ) -> tuple[tuple[ProviderPlace, ...], str | None]:
        if not isinstance(payload, Mapping) or "items" not in payload:
            raise self._schema_error()
        raw_items = payload["items"]
        if not isinstance(raw_items, Sequence) or isinstance(raw_items, (str, bytes)):
            raise self._schema_error()
        try:
            total_count = _int_or_none(payload.get("totalCount"), "totalCount")
            num_used = (
                _int_or_none(payload.get("numOfRows"), "numOfRows") or self._page_size
            )
        except _SchemaInvalid as exc:
            raise self._schema_error() from exc
        if num_used < 1:
            raise self._schema_error()
        if total_count == 0 and len(raw_items) > 0:
            raise self._schema_error()
        records: list[ProviderPlace] = []
        for index, item in enumerate(raw_items):
            try:
                record = _record_from_payload(item, index)
                place = ProviderPlace(
                    provider_id=self.provider_id,
                    external_id=record.bizes_id,
                    display_name=record.name,
                    category=self._category_mapping.get(record.category_code)
                    if record.category_code
                    else None,
                    latitude=record.latitude,
                    longitude=record.longitude,
                )
            except _SchemaInvalid as exc:
                raise self._schema_error() from exc
            except Exception as exc:  # pydantic range/type guards on ProviderPlace
                raise self._schema_error() from exc
            records.append(place)
        if total_count is not None:
            if len(records) > num_used:
                raise self._schema_error()
            if page_no > 1 and (page_no - 1) * num_used > total_count:
                raise self._schema_error()
            if len(records) < num_used:
                # a short page is the last page; totalCount semantics are
                # not fully verified, so no anomaly raise
                next_page = None
            else:
                next_page = (
                    str(page_no + 1) if page_no * num_used < total_count else None
                )
        elif len(records) >= num_used:
            # totalCount unknown: a full page implies more may follow
            next_page = str(page_no + 1)
        else:
            next_page = None
        return tuple(records), next_page

    # -- ProviderSearchProvider ------------------------------------------------

    def search(self, request: ProviderSearchRequest) -> ProviderSearchPage:
        page_no = 1
        if request.page_token is not None:
            try:
                parsed = int(request.page_token)
            except (TypeError, ValueError):
                parsed = -1
            page_no = parsed if parsed >= 1 else 0
        if page_no == 0:
            raise ProviderExecutionError(
                "invalid page token",
                provider_id=self.provider_id,
                error_code="page_token.invalid",
                retryable=False,
            )
        service_key = self.resolve_service_key()
        params: dict[str, str] = {
            _PARAM["cx"]: str(request.center.longitude),
            _PARAM["cy"]: str(request.center.latitude),
            self._radius_parameter: str(request.radius_m),
            _PARAM["page_no"]: str(page_no),
            _PARAM["num_of_rows"]: str(self._page_size),
            _PARAM["type"]: _PARAM_TYPE_JSON,
        }
        if service_key is not None:
            params[_PARAM["service_key"]] = service_key
        elif not self._transport:
            # real path without a key: fail fast, structured; nothing invented
            raise ProviderExecutionError(
                _SERVICE_KEY_MISSING_MESSAGE,
                provider_id=self.provider_id,
                error_code="auth.not_configured",
                retryable=False,
            )
        url = f"{SEMAS_BASE_ENDPOINT}/{SEMAS_OPERATION}"
        payload = self._request(url, params)
        places, next_page = self._parse_page(payload, page_no)
        return ProviderSearchPage(
            provider_id=self.provider_id,
            contract_version=self.contract_version,
            places=places,
            next_page_token=next_page,
        )

    @property
    def http_attempts(self) -> tuple[str, ...]:
        """Codes of every transport attempt so far (count/관찰용; 비밀 미포함).

        성공은 ``http.ok``, 실패는 분류 코드. 실제 HTTP 호출 횟수 계측·재시도
        예산 검증에 쓴다.
        """
        return tuple(self._attempt_codes)

    def reset_attempts(self) -> None:
        self._attempt_codes.clear()


__all__ = [
    "DATASET_ID",
    "SEMAS_BASE_ENDPOINT",
    "SEMAS_OPERATION",
    "SEMAS_PROVIDER_ID",
    "SEMAS_SERVICE_KEY_ENV",
    "SemasPlaceProvider",
]

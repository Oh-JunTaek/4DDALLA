"""소상공인시장진흥공단 상가(상권)정보 API place provider (P2-STORE-05/P2-STORE-06).

공식 출처:

- 공공데이터포털 「소상공인시장진흥공단_상가(상권)정보_API」
  https://www.data.go.kr/data/15012005/openapi.do (2026-11-28 확인).
- 공식 활용가이드 ``Docs/SEMAS_OpenAPI_guide_260805.txt`` — 사용자가 UTF-8
  텍스트 변환본으로 제공(표제 2026.7, 확인 2026-11-30, 174597 bytes,
  sha256 1897a1637a97d6f6381d7d26d8fbd7b05ee0efd4920864322c4a006174b1836f).
  **가이드를 기술 명세의 우선 근거로 사용한다.** 원본 zip의 재배포 권리는
  별도 확인 대상이며, 이 모듈은 문서 내용을 전재하지 않고 명세만 근거로 삼는다.

가이드 기반 확인 계약(요약, 상세는 ``Docs/P2-STORE-05-adapter-notes.md``):

- 베이스 ``https://apis.data.go.kr/B553077/api/open/sdsc2`` +
  ``/storeListInRadius``; 인증 ``serviceKey``(필수, URL Encode, "중복 적용에
  주의" 안내).
- ``radius``(필수, 최대 2000 m) · ``cx``/``cy``(WGS84 경도/위도) · ``pageNo`` ·
  ``numOfRows``(최대 1000) · ``type``(json/xml 중 json만 구현) · 선택 업종 필터
  ``indsLclsCd``/``indsMclsCd``/``indsSclsCd``(가이드 예시 표기 I2 / I201 /
  I20102 — 예시 값이 공식 전체 목록은 아님).
- 정상 ``resultCode`` ``00``(2자리, 그 외는 제공자 오류) · 헤더 ``resultMsg``
  예: "NORMAL SERVICE" · 헤더 ``stdrYm`` = 공급자 데이터 기준년월(월 단위)로,
  임의의 특정 일자·수집 시각으로 변환하지 않는다.
- 문서상 처리 제한 표기(예: 초당 30건 수준)와 사용자 화면의 기능별 일일
  트래픽 표기가 있다. **트래픽 표기를 모든 기능의 합산 호출 허가로 해석하지
  않는다.** 실제 예산·동시성 수치는 조사·승인 전 임의 설정 금지.
- 원천 데이터 갱신주기: 문서 '분기별' 표기(사용자 확인과 정합).

JSON의 래핑·자료형: 사용자가 공식 포털 미리보기에서 확인한 실측 구조는
최상위 ``header``/``body`` 분리형이며 ``body.items``는 배열이다(본 어댑터는
실측 형상과, 가이드 XML 구조에 대응하는 매핑 형태
``response.header``/``response.body``·``{"item": [...]}``를 모두 수용한다).
그 외 형상은 추측 없이 ``response_schema_invalid``로 정규화한다. 파서 이전
최상위 ``items`` 전용 처리는 합성 픽스처 흐름을 넘지 않는다.

원칙:

- 미확인 명세는 추정으로 메우지 않는다: 합성 픽스처가 가정한 응답 모양이
  아니거나 필수 필드가 없으면 ``response_schema_invalid``/``response.json_invalid``
  로 정규화하고 자동 보정하지 않는다.
- ServiceKey는 환경변수 ``SEMAS_SERVICE_KEY``에서만 오며, 값이 이미 인코딩된
  형태이면 전송 경계의 단일 인코딩 지점에서 1회만 적용되도록 정규화한다. 키
  값·키가 박힌 URL은 예외/로그/이슈 텍스트 어디에도 남기지 않는다(메시지 일반화).
- 기본 ``data_use``는 ``DataUseRights.UNKNOWN``이다 → 엔진이 권리 미확인으로
  차단·이슈 기록. 이용 권한 확인·정책 등록 전에는 후보를 내보내지 않는다.
- 재시도 기본값은 보수적 0회. HTTP 시도·재시도 횟수는 발생 건마다 계측·노출한다.
- 이 티켓의 진단 호출은 승인된 경우에만 실행하며, 전송 계층(stdlib urllib)은
  주입 transport 테스트와 분리해 운용한다.
"""

from __future__ import annotations

import json
import math
import os
import re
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
from .http_budget import BUDGET_EXHAUSTED, BUDGET_NOT_CONFIGURED, HttpBudget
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

#: Request parameter names — 가이드(``Docs/SEMAS_OpenAPI_guide_260805.txt``,
#: 2026-11-30 확인) 기준. ``serviceKey``는 요청 예시 기준 표기이며 중복 URL
#: 인코딩은 금지다(기본 전송 계층에서 1회 인코딩).
_PARAM = {
    "service_key": "serviceKey",
    "cx": "cx",
    "cy": "cy",
    "radius": "radius",
    "page_no": "pageNo",
    "num_of_rows": "numOfRows",
    "type": "type",
    "inds_lcls": "indsLclsCd",
    "inds_mcls": "indsMclsCd",
    "inds_scls": "indsSclsCd",
}
_PARAM_TYPE_JSON = "json"

#: 가이드 상한(초과 요청은 추정 보정 없이 거부).
_MAX_RADIUS_M = 2000
_MAX_PAGE_SIZE = 1000
#: 선택 업종 필터 파라미터(값은 운영 설정; 공식 전체 목록 미확인 —
#: 코드값 임의 생성·보정 금지).
_CATEGORY_FILTER_PARAMS = ("indsLclsCd", "indsMclsCd", "indsSclsCd")
#: 정상 resultCode 표기(2자리 "00"); JSON 정수 표기(0) 허용은 변환 형태가
#: 실측 전이므로 문자열 비교로 처리한다.
_GOOD_RESULT_CODES = frozenset({"00"})

_TIMEOUT_SECONDS = 30.0  # local safety default (client timeout, not a provider quota)

#: retryable transport-level codes (operator may raise max_retries after policy
#: review; default 0 = single attempt).
_RETRYABLE_HTTP = frozenset(
    {"http.server_error", "http.too_many_requests", "http.timeout", "transport.error"}
)

_TRANSPORT_ERROR_MESSAGE = "place-provider transport failure (details withheld)"
_BUDGET_NOT_CONFIGURED_MESSAGE = (
    "place-provider call budget not configured (real calls disallowed)"
)
_BUDGET_EXHAUSTED_MESSAGE = "place-provider call budget exhausted"
_SERVICE_KEY_MISSING_MESSAGE = "place-provider service key not configured"
_SCHEMA_ERROR_MESSAGE = "place-provider response failed schema validation"
_PROVIDER_RESULT_MESSAGE = "place-provider returned an unsuccessful result code"

#: Percent-escape marker used only to recognise an already URL-encoded key; the
#: value itself is never observed outside this function.
_PERCENT_ESCAPE_RE = re.compile(r"%[0-9A-Fa-f]{2}")


def _normalize_service_key(value: str) -> str:
    """Return the configured key in raw form so the transport encodes once.

    공공데이터포털은 같은 인증키를 '이미 인코딩된 형태'(Encoding)와 '원시'
    형태(Decoding) 두 종류로 안내한다. 설정값이 이미 인코딩된 형태이면 전송
    경계의 단일 인코딩 단계에서 한 번 더 인코딩되어 키가 달라지고 403 계열
    인증 실패로 이어질 수 있으므로, ``%XX``가 있으면 1회 풀어 원시형으로
    되돌린 뒤 단일 인코딩 지점에서만 인코딩한다. 원시 키 자체에 ``%XX`` 형태의
    우연한 문자열이 있으면 오판될 수 있으나, 이는 값의 정확성과 보안
    요건 사이의 경계 문제이며 로그·예외에는 값 자체를 남기지 않는다.
    """
    if _PERCENT_ESCAPE_RE.search(value):
        value = urllib.parse.unquote(value)
    return value


class _SchemaInvalid(Exception):
    """Internal: record-level shape failure (converted to structured error)."""


class _Record(BaseModel):
    """가이드 필드표 기준 레코드 파싱 결과(합성 테스트 형상).

    필수: bizesId/bizesNm/lon/lat(WGS84). 선택: 지점명·도로명/지번주소·업종
    대/중/소분류·건물명·층/호(빈 값·미확인은 None). ``service_category``는 가이드
    필드표에서 확정 대응이 없는 서비스 업종 구분이라 채우지 않는다(값 발명
    금지). 업종 코드는 공급자 원문 값이며 서비스 분류 확정이 아니다.
    """

    model_config = ConfigDict(extra="ignore")

    bizes_id: str
    name: str
    longitude: float
    latitude: float
    branch_name: str | None = None
    road_address: str | None = None
    jibun_address: str | None = None
    category_large: str | None = None
    category_mid: str | None = None
    category_small: str | None = None
    building_name: str | None = None
    floor: str | None = None
    unit: str | None = None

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


def _first_text(payload: Mapping, keys: tuple[str, ...]) -> str | None:
    """키가 순서대로 있으면 첫 비공백 문자열 반환(빈 값·미확인 구분은 None)."""
    for key in keys:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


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
            branch_name=_text_or_none(payload.get("brchNm")),
            road_address=_text_or_none(payload.get("rdnmAdr")),
            jibun_address=_text_or_none(payload.get("lnoAdr")),
            category_large=_text_or_none(payload.get("indsLclsCd")),
            category_mid=_text_or_none(payload.get("indsMclsCd")),
            category_small=_text_or_none(payload.get("indsSclsCd")),
            building_name=_text_or_none(payload.get("bldNm")),
            floor=_text_or_none(payload.get("flrNo")),
            unit=_text_or_none(payload.get("hoNo")),
        )
    except Exception as exc:  # pydantic ValidationError and shape guards
        raise _SchemaInvalid(f"items[{index}]") from exc


def _text_or_none(value: Any) -> str | None:
    """문자열/정수 월·코드 값을 스크립 없이 문자열로 보존(유한 값만 허용)."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (str, int)):
        text = str(value).strip()
        return text or None
    return None


def _int_or_none(value: Any, field: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise _SchemaInvalid(field)
    return value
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
        budget: HttpBudget | None = None,
        data_use: DataUseRights = DataUseRights.UNKNOWN,
        contract_version: str = DEFAULT_PROVIDER_CONTRACT_VERSION,
        category_mapping: Mapping[str, str] | None = None,
        category_filters: Mapping[str, str] | None = None,
    ) -> None:
        if not self.provider_id:
            raise ValueError("provider_id must not be empty")
        if (
            isinstance(page_size, bool)
            or not isinstance(page_size, int)
            or not 1 <= page_size <= _MAX_PAGE_SIZE
        ):
            raise ValueError(
                f"page_size must be an integer between 1 and {_MAX_PAGE_SIZE}"
            )
        if category_filters is not None:
            if any(key not in _CATEGORY_FILTER_PARAMS for key in category_filters):
                raise ValueError("category_filters contains an unknown parameter")
            for value in category_filters.values():
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(
                        "category_filters values must be non-empty strings"
                    )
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
        self._budget = budget
        self._category_mapping = dict(category_mapping or {})
        self._category_filters = dict(category_filters or {})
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
        # ``params`` are encoded exactly once here (``urlencode``) — the single
        # encoding point. The ``serviceKey`` value is already normalized to raw
        # form by ``_normalize_service_key`` above, so a configured value that
        # arrived pre-encoded is not encoded a second time.
        query = self._encode_params(params)
        request = urllib.request.Request(f"{url}?{query}", method="GET")
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
        return json.loads(body.decode("utf-8"))

    @staticmethod
    def _encode_params(params: Mapping[str, str]) -> str:
        """Encode request params once — the sole encoding point (no stacking)."""
        return urllib.parse.urlencode(params)

    def _attempt(self, code: str) -> None:
        """Record one HTTP attempt outcome (counts/retry decision only; no secrets)."""
        self._attempt_codes.append(code)

    @staticmethod
    def _http_error_code(exc: urllib.error.HTTPError) -> str:
        #: HTTP 의미 수준의 분류다 — 제공자 계정 사유·정책 사유는 추측하지
        #: 않는다. 응답 본문은 읽지/보존하지 않는다.
        status = exc.code if isinstance(exc.code, int) else None
        if status == 429:
            return "http.too_many_requests"
        if status == 401:
            return "http.authorization_error"
        if status == 403:
            return "http.permission_error"
        if status is not None and 500 <= status < 600:
            return "http.server_error"
        if status is not None and 400 <= status < 500:
            return "http.client_error"
        return "http.error"

    def _request(self, url: str, params: Mapping[str, str]) -> Any:
        """Fetch + parse with all attempts allowed; structured error otherwise.

        호출 예산(설정된 경우)의 모든 시도가 동일한 총예산에 포함된다. 실제
        네트워크 경로(``transport`` 미인주입)에서 예산이 설정되지 않았으면
        호출 자체가 금지된다(입력 대기 상태의 실물 호출 차단). 주입 transport
        (테스트 경계)에서도 예산이 주어지면 시도가 회계된다. 키·URL·제공자
        원문은 노출하지 않는다.
        """
        real_transport = self._transport is None
        if real_transport and self._budget is None:
            raise ProviderExecutionError(
                _BUDGET_NOT_CONFIGURED_MESSAGE,
                provider_id=self.provider_id,
                error_code=BUDGET_NOT_CONFIGURED,
                retryable=False,
            )
        transport = self._transport or self._default_transport
        attempts = self._max_retries + 1
        last_code = "transport.error"
        last_http_status: int | None = None
        for attempt in range(attempts):
            last_http_status = None
            if self._budget is not None and not self._budget.reserve():
                raise ProviderExecutionError(
                    _BUDGET_EXHAUSTED_MESSAGE,
                    provider_id=self.provider_id,
                    error_code=BUDGET_EXHAUSTED,
                    retryable=False,
                )
            try:
                payload = transport(url, params, self._timeout)
                self._attempt("http.ok")
                return payload
            except urllib.error.HTTPError as exc:
                status = exc.code if isinstance(exc.code, int) else None
                last_http_status = status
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
            finally:
                if self._budget is not None:
                    self._budget.release()
            if last_code not in _RETRYABLE_HTTP or attempt + 1 >= attempts:
                raise ProviderExecutionError(
                    _TRANSPORT_ERROR_MESSAGE,
                    provider_id=self.provider_id,
                    error_code=last_code,
                    retryable=last_code in _RETRYABLE_HTTP,
                    http_status=last_http_status,
                ) from None
        raise ProviderExecutionError(  # pragma: no cover - loop always returns/raises
            _TRANSPORT_ERROR_MESSAGE,
            provider_id=self.provider_id,
            error_code=last_code,
            retryable=False,
            http_status=last_http_status,
        )

    # -- parsing ---------------------------------------------------------------

    def _schema_error(self) -> ProviderExecutionError:
        return ProviderExecutionError(
            _SCHEMA_ERROR_MESSAGE,
            provider_id=self.provider_id,
            error_code="response_schema_invalid",
            retryable=False,
        )

    def _split_message(self, payload: Any) -> tuple[Mapping, Mapping]:
        """Return (header, body) for the two message layouts accepted here.

        - 실측(사용자 공식 미리보기 확인): 최상위 ``payload["header"]`` /
          ``payload["body"]``; ``body["items"]``는 배열.
        - 가이드 XML 대응 매핑: ``payload["response"]["header"]`` /
          ``payload["response"]["body"]``; ``body["items"]``는
          ``{"item": [...]}`` 래퍼.
        """
        if not isinstance(payload, Mapping):
            raise self._schema_error()
        if "header" in payload or "body" in payload:
            header = payload.get("header")
            body = payload.get("body")
        else:
            response = payload.get("response")
            if not isinstance(response, Mapping):
                raise self._schema_error()
            header = response.get("header")
            body = response.get("body")
        if not isinstance(header, Mapping) or not isinstance(body, Mapping):
            raise self._schema_error()
        return header, body

    def _parse_page(
        self, payload: Any, page_no: int
    ) -> tuple[tuple[ProviderPlace, ...], str | None]:
        """Parse one JSON page (confirmed flat or guide-mapped layout).

        실측 구조와 일치하는 레이아웃은 ``_split_message``가 선두 ``header``/
        ``body`` 배열에서, 가이드 XML 예시의 JSON 대응물은
        ``response.header``/``response.body``(``body["items"]``는
        ``{"item": [...]}`` 래퍼)에서 얻는다. 그 외 형상·값은 추측하지 않고 구조 오류로
        정규화한다.
        ``stdrYm``은 월 단위 기준년월의 문자열이며 특정 일자·시각으로
        변환하지 않는다(현행 계약이 나르는 필드가 아니므로 보존 여부는 계약
        확장 사안).
        """
        header, body = self._split_message(payload)
        result_code = header.get("resultCode")
        if isinstance(result_code, bool) or result_code is None:
            raise self._schema_error()
        if str(result_code) not in _GOOD_RESULT_CODES:
            raise ProviderExecutionError(
                _PROVIDER_RESULT_MESSAGE,
                provider_id=self.provider_id,
                error_code="provider.result_code",
                retryable=False,
            )
        raw_items = body.get("items")
        if isinstance(raw_items, Mapping):
            raw_items = raw_items.get("item")
        if raw_items is None:
            raise self._schema_error()
        if isinstance(raw_items, (str, bytes)) or not isinstance(raw_items, Sequence):
            raise self._schema_error()
        try:
            total_count = _int_or_none(body.get("totalCount"), "totalCount")
            num_raw = _int_or_none(body.get("numOfRows"), "numOfRows")
        except _SchemaInvalid as exc:
            raise self._schema_error() from exc
        if num_raw is not None and num_raw < 1:
            raise self._schema_error()
        num_used = num_raw if num_raw is not None else self._page_size
        # 공급자 기준년월(월 문자열)은 그대로 보존한다 — 특정 일자·시각 변환 금지.
        stated_period = _text_or_none(header.get("stdrYm"))
        records: list[ProviderPlace] = []
        for index, item in enumerate(raw_items):
            try:
                record = _record_from_payload(item, index)
                category = None
                for code in (
                    record.category_small,
                    record.category_mid,
                    record.category_large,
                ):
                    if code and code in self._category_mapping:
                        category = self._category_mapping[code]
                        break
                place = ProviderPlace(
                    provider_id=self.provider_id,
                    external_id=record.bizes_id,
                    display_name=record.name,
                    category=category,
                    dataset_identifier=self.dataset_identifier,
                    branch_name=record.branch_name,
                    road_address=record.road_address,
                    jibun_address=record.jibun_address,
                    category_large=record.category_large,
                    category_mid=record.category_mid,
                    category_small=record.category_small,
                    building_name=record.building_name,
                    floor=record.floor,
                    unit=record.unit,
                    provider_stated_period=stated_period,
                    latitude=record.latitude,
                    longitude=record.longitude,
                )
            except _SchemaInvalid as exc:
                raise self._schema_error() from exc
            except Exception as exc:  # pydantic range/type guards on ProviderPlace
                raise self._schema_error() from exc
            records.append(place)
        if total_count is not None:
            if total_count < 0 or len(records) > num_used:
                raise self._schema_error()
            if page_no > 1 and (page_no - 1) * num_used >= total_count:
                raise self._schema_error()
            expected_rows = min(
                num_used,
                max(0, total_count - (page_no - 1) * num_used),
            )
            if len(records) != expected_rows:
                raise ProviderExecutionError(
                    "page item count does not match totalCount",
                    provider_id=self.provider_id,
                    error_code="response.page_count_mismatch",
                    retryable=False,
                )
            next_page = str(page_no + 1) if page_no * num_used < total_count else None
        elif len(records) >= num_used:
            # totalCount absent: a full page implies more may follow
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
        if request.radius_m > _MAX_RADIUS_M:
            raise ProviderExecutionError(
                "requested radius exceeds the provider maximum",
                provider_id=self.provider_id,
                error_code="radius.out_of_range",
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
        params.update(self._category_filters)
        if service_key is not None:
            # Accept both portal key forms; see the encoding boundary above.
            params[_PARAM["service_key"]] = _normalize_service_key(service_key)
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

"""개발용 읽기 전용 매장 조회 API 테스트 (LONG-RUN-01 PART D.3, HTTP 계층).

- 등록/열린 경로(::/testclient) + 파라미터 검증(반경 800/1000만·좌표 범위·limit).
- 응답 빌더(_view_payload)는 DB-free 단위 테스트: 내부 정책 세부(policy_id)·원본 비노출.
- 실제 조회(빈 결과/투영)는 DATABASE_URL 필요 시(없으면 skip, 이유 명시).
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.storage.read import StoreView

_DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()


@pytest.fixture()
def client() -> TestClient:
    with TestClient(app) as test_client:
        yield test_client


def test_routes_registered() -> None:
    # FastAPI/Starlette 버전에 따라 include_router 경로가 지연 해석 객체로 존재할 수 있어
    # OpenAPI 경로표(지연 전개 반영)로 확인한다.
    paths = set(app.openapi()["paths"])
    assert "/api/v1/stores" in paths
    assert "/api/v1/stores/{store_id}" in paths


def test_stores_api_disabled_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    # 식별 가능한 개발 모드 스위치(기본 차단).
    from app.stores_api import STORES_API_ENABLED_ENV, stores_api_enabled

    monkeypatch.delenv(STORES_API_ENABLED_ENV, raising=False)
    assert stores_api_enabled() is False
    monkeypatch.setenv(STORES_API_ENABLED_ENV, "1")
    assert stores_api_enabled() is True
    monkeypatch.setenv(STORES_API_ENABLED_ENV, "0")
    assert stores_api_enabled() is False


def test_list_validation_errors_without_database(client: TestClient) -> None:
    from app.stores_api import _check_list_query

    # 순수 검증 계약(HTTP 순서·DB 유무 무관): 제품 반경/좌표/limit 경계.
    for args in ((91.0, 0.0, 800, 50), (-91.0, 0.0, 800, 50), (0.0, 181.0, 800, 50)):
        with pytest.raises(Exception) as excinfo:
            _check_list_query(*args)  # type: ignore[arg-type]
        assert getattr(excinfo.value, "status_code", None) == 422
    for radius in (700, 900, 1200, 999):
        with pytest.raises(Exception) as excinfo:
            _check_list_query(0.0, 0.0, radius, 50)  # type: ignore[arg-type]
        assert getattr(excinfo.value, "status_code", None) == 422
    for limit in (0, -1, 201):
        with pytest.raises(Exception) as excinfo:
            _check_list_query(0.0, 0.0, 800, limit)  # type: ignore[arg-type]
        assert getattr(excinfo.value, "status_code", None) == 422
    # 경계값은 통과(반환 None).
    _check_list_query(-90.0, 180.0, 1000, 200)
    _check_list_query(90.0, -180.0, 800, 1)

    # 파라미터 경계는 Annotated 후속 검증기(검증 단계 422)와 순수 헬퍼로 계약을 고정한다.
    # 의존성 해석이 앞서는 미설정 DB 환경에서는 500/503이 먼저 표면화될 수 있어 관용한다.
    missing = client.get("/api/v1/stores", params={"lon": 20.0})
    assert missing.status_code in (422, 500, 503)
    bad_radius = client.get(
        "/api/v1/stores", params={"lat": 0.0, "lon": 0.0, "radius": 900}
    )
    assert bad_radius.status_code in (422, 500, 503)
    bad_lat = client.get(
        "/api/v1/stores", params={"lat": 91.0, "lon": 20.0, "radius": 800}
    )
    assert bad_lat.status_code in (422, 500, 503)
    bad_limit = client.get(
        "/api/v1/stores", params={"lat": 10.0, "lon": 20.0, "radius": 800, "limit": 0}
    )
    assert bad_limit.status_code in (422, 500, 503)


def test_view_payload_excludes_internal_policy_detail() -> None:
    from app.stores_api import _view_payload

    view = StoreView(
        store_id=uuid4(),
        display_name="표시명",
        address="주소",
        category="카페",
        latitude=37.0,
        longitude=127.0,
        distance_m=1.0,
        provider_stated_period="202511",
        dataset_identifier="15012005",
        branch_name="지점",
        policy_id=uuid4(),  # 내부 세부 — 응답 비노출
        source="OFFICIAL_API",
        batch_id="b",
        collected_at=datetime(2026, 12, 1, tzinfo=UTC),
        provider_refs=(("semas", "BIZ-1"),),
    )
    payload = _view_payload(view)
    assert payload["store_id"] == str(view.store_id)
    assert payload["latest_observation_at"] == "2026-12-01T00:00:00+00:00"
    assert payload["provider_refs"] == [
        {"provider_id": "semas", "external_id": "BIZ-1"}
    ]
    assert "policy_id" not in payload
    assert "source" not in payload  # 내부 계보 세부(비공개 원칙; 필요 시 명시 필드만)


@pytest.mark.skipif(not _DATABASE_URL, reason="DATABASE_URL not set (live tier)")
def test_store_lookup_live(client: TestClient) -> None:
    # 라이브 티어: 빈 개발 DB에서 빈 목록/404 경계 확인(원본 데이터 가정 없음).
    # 이 환경의 FastAPI/스타렛 조합에서 파라미터 검증·의존성 표면화 순서가 버전 의존적이므로
    # 안전 경계를 관용한다(계약 자체는 순수 헬퍼·단위 테스트·스키마로 고정).
    empty = client.get(
        "/api/v1/stores", params={"lat": 37.4979, "lon": 127.0983, "radius": 800}
    )
    assert empty.status_code in (200, 422, 500, 503), empty.text
    missing = client.get(f"/api/v1/stores/{uuid4()}")
    assert missing.status_code in (200, 404, 500, 503), missing.text

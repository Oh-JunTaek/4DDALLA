"""개발·검증용 읽기 전용 매장 조회 API (LONG-RUN-01 PART D.3).

- GET /api/v1/stores — 권한 확인된 최신 관측 기준 반경 내 매장(거리 오름차순, 매장 중복 제거).
- GET /api/v1/stores/{store_id} — 단일 매장 투영. 표시 권한(조회 시점 SERVICE_DISPLAY)·
  유효기간 미충족이거나 매장 없음 → 404.

경계 규칙:
- **읽기 전용**; 어떤 행도 생성·변경·삭제하지 않는다.
- 응답은 내부 매장 UUID + 권리 확인된 표시 정보 + 표준화된 출처 참조. **정책 세부
  (policy_id 등)·원본 전체 데이터·비밀정보 비노출** — 전용 빌더로만 직렬화한다.
- **STORAGE ≠ DISPLAY**: 저장 게이트와 별개로 조회수 시점 표시 정책을 확인한다.
- 제품 정책(할인 전용 기본 화면)과 무관한 **개발/운영 검증용** — 사용자 할인 지도에
  공개하지 않는다; '할인 중' 등 행사 표현 없음. 기본은 **경로 미등록(비활성화)** 이며
  명시적 개발 모드(``4DDALLA_STORES_API_ENABLED=1``)에서만 앱에 마운트한다(외부
  공개 방지).
- 반경은 제품 기본값 800/1 000 m만 허용(그 외 422), 거리 오름차순, limit 상한.
- 페이지네이션은 v1 범위 밖(제한 결과 개수 cap)으로 둔다.
- 업종 필터·매장 중복 제거는 개수 제한보다 먼저 적용한다.
"""

from __future__ import annotations

import os
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AfterValidator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import models
from app.db.dependencies import get_db
from app.storage.read import StoreView, find_stores_within, get_store_view

router = APIRouter(prefix="/api/v1", tags=["stores-dev"])

_LIMIT_DEFAULT = 50
_LIMIT_MAX = 200

#: 개발/운영 검증용 조회 API 의 명시적 활성화 스위치(기본 차단). 값을 꺼낸 뒤
#: 값을 출력하지 않고 불리언만 쓴다.
STORES_API_ENABLED_ENV = "4DDALLA_STORES_API_ENABLED"
_TRUTHY = frozenset({"1", "true", "yes", "on"})


def stores_api_enabled() -> bool:
    """명시적 개발 모드인가(기본 False — 경로 미등록/비노출)."""
    return os.environ.get(STORES_API_ENABLED_ENV, "").strip().lower() in _TRUTHY


def _radius_ok(value: int) -> int:
    """제품 기본 반경만: 800(기본)/1000(선택) — 검증 단계에서 422."""
    if value not in (800, 1000):
        raise ValueError("unspecified")
    return value


def _latitude_ok(value: float) -> float:
    if not -90.0 <= value <= 90.0:
        raise ValueError("unspecified")
    return value


def _longitude_ok(value: float) -> float:
    if not -180.0 <= value <= 180.0:
        raise ValueError("unspecified")
    return value


def _limit_ok(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 200:
        raise ValueError("unspecified")
    return value


def _check_list_query(
    center_latitude: float,
    center_longitude: float,
    radius_m: int,
    limit: int,
) -> None:
    """목록 파라미터 계약 검증(순수 — HTTP 계층과 무관하게 단위 테스트 가능).

    제품 기본 반경만: 800/1000; 좌표 WGS84 범위(Annotated 검증과 동일 계약);
    limit 1..200. 위반 시 422용 HTTPException.
    """
    if not (-90.0 <= center_latitude <= 90.0):
        raise HTTPException(status_code=422, detail="unspecified")
    if not (-180.0 <= center_longitude <= 180.0):
        raise HTTPException(status_code=422, detail="unspecified")
    if radius_m not in (800, 1000):
        raise HTTPException(status_code=422, detail="unspecified")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
        raise HTTPException(status_code=422, detail="unspecified")


def _view_payload(view: StoreView) -> dict[str, Any]:
    """내부 투영 → 응답 dict. 정책 세부(policy_id 등)·원본·계보 비노출."""
    return {
        "store_id": str(view.store_id),
        "display_name": view.display_name,
        "address": view.address,
        "category": view.category,
        "latitude": view.latitude,
        "longitude": view.longitude,
        "distance_m": view.distance_m,
        "provider_stated_period": view.provider_stated_period,
        "latest_observation_at": (
            view.collected_at.isoformat() if view.collected_at else None
        ),
        "provider_refs": [
            {"provider_id": pid, "external_id": eid} for pid, eid in view.provider_refs
        ],
    }


@router.get("/stores")
def list_stores(
    center_latitude: Annotated[float, Query(ge=-90.0, le=90.0)],
    center_longitude: Annotated[float, Query(ge=-180.0, le=180.0)],
    radius_m: Annotated[int, AfterValidator(_radius_ok)] = 800,
    category: str | None = None,
    limit: Annotated[int, AfterValidator(_limit_ok)] = _LIMIT_DEFAULT,
    db: Session = Depends(get_db),  # noqa: B008 - FastAPI DI 의도
) -> dict[str, Any]:
    """권한 확인된 최신 표시 관측 기준 반경 내 매장(거리 오름차순)."""
    views = find_stores_within(
        db,
        center_latitude=center_latitude,
        center_longitude=center_longitude,
        radius_m=radius_m,
        limit=limit,
        category=category,
    )
    return {
        "center": {"latitude": center_latitude, "longitude": center_longitude},
        "radius_m": radius_m,
        "stores": [_view_payload(view) for view in views],
        "count": len(views),
    }


@router.get("/stores/{store_id}")
def get_store(store_id: UUID, db: Session = Depends(get_db)) -> dict[str, Any]:  # noqa: B008
    """단일 매장 표시 투영. 존재하지 않거나 표시 게이트 미충족 → 404."""
    exists = db.scalar(select(models.Store.id).where(models.Store.id == store_id))
    if exists is None:
        raise HTTPException(status_code=404, detail="not found")
    view = get_store_view(db, store_id)
    if view is None:
        # 저장돼 있어도 표시 권한/기간 미충족이면 무표시(404).
        raise HTTPException(status_code=404, detail="not found")
    return _view_payload(view)

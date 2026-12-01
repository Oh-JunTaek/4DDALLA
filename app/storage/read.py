"""권리 확인 반경 조회 — 허용된 최신 관측의 읽기 전용 투영 (A.6, PART A.3).

`app.storage.service.StoreStorage`가 쓰기와 정책 게이트를 담당한다면, 이 모듈은
조회 쪽 투영이다. `stores.location`은 현재 저장 서비스가 채우지 않으므로
PostGIS 지리 연산은 권한이 확인된 `place_observations` 좌표(공급자 기준 WGS84
경도/위도, 도 단위)를 읽어서 수행한다.

- 좌표는 WGS84 (경도, 위도) 순서로 `ST_Point`에 결합한다(순서 뒤바뀜 금지);
- 거리는 `geography` 기준 미터;
- **정책 판정은 `app.storage.policy.resolve_policy` 단일 진실원을 쓴다**
  (저장 게이트와 동일 규칙: 공급자 ACTIVE·데이터셋 범위·적용창·목적별 허용·
  모호성 차단). 저장≠표시: 같은 판정 구조로 목적만 `SERVICE_DISPLAY` 다.
- `ref` 별 "조회 시점 허용"인 관측만 후보이며 그중 최신을 쓴다. 권리 없는
  관측이 "최신 시각 선택"에 혼입하지 않는다; 권리 판정이 먼저다.
- 같은 `collected_at` 이 여러 개면 `(collected_at, batch_id, id)` 로 결정적으로
  선택한다(구현 의존 순서·임의 선택 금지).
- 매장 중복 제거 뒤에 거리 정렬·개수 제한을 적용한다(제한이 중복 제거보다
  먼저 오지 않는다).
- 반환값에 관측·정책·출처를 실어 추적 가능하게 한다.

읽기 전용: 어떤 행도 생성·변경·삭제하지 않는다. 실제 서비스 공급자의 검색/표시
권리 확인과 내부 개발/운영 검증 범위는 별도 판정이다(스토리지 권한이 표시
권한을 대체하지 않는다).
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from geoalchemy2 import Geography
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.contracts.enums import PolicyPurpose
from app.db import models
from app.storage.policy import resolve_policy

__all__ = ["StoreView", "find_stores_within", "get_store_view"]


@dataclass(frozen=True, slots=True)
class StoreView:
    """한 매장의 조회 투영 — 내부 UUID + 권리 확인된 표시 정보 + 출처."""

    store_id: uuid.UUID
    display_name: str | None
    address: str | None
    category: str | None
    latitude: float | None
    longitude: float | None
    distance_m: float | None  # geography ST_Distance(미터)
    provider_stated_period: str | None
    dataset_identifier: str | None
    branch_name: str | None
    policy_id: uuid.UUID | None
    source: str | None
    batch_id: str | None
    collected_at: datetime | None
    provider_refs: tuple[tuple[str, str], ...]


def _aware_utc(value: datetime, field: str) -> datetime:
    if (
        not isinstance(value, datetime)
        or value.tzinfo is None
        or value.utcoffset() is None
    ):
        raise ValueError(f"{field} must be a timezone-aware datetime")
    return value


def _finite(value: float, field: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{field} must be a real number")
    number = float(value)
    if not math.isfinite(number) or not low <= number <= high:
        raise ValueError(f"{field} is outside [{low}, {high}] or not finite")
    return number


def _allowed(
    session: Session,
    decision_cache: dict[tuple[uuid.UUID, str | None], tuple[bool, uuid.UUID | None]],
    *,
    provider_id: uuid.UUID,
    dataset_identifier: str | None,
    when: datetime,
) -> tuple[bool, uuid.UUID | None]:
    """조회 시점 SERVICE_DISPLAY 허용 여부와 확정 정책(공통 판정·캐시)."""
    key = (provider_id, dataset_identifier)
    if key not in decision_cache:
        policy_id, reason = resolve_policy(
            session,
            provider_id=provider_id,
            dataset_identifier=dataset_identifier,
            at=when,
            purpose=PolicyPurpose.SERVICE_DISPLAY,
        )
        decision_cache[key] = (reason is None, policy_id)
    return decision_cache[key]


def _center_geo(lon: float, lat: float) -> Any:
    geo_point = Geography(geometry_type="Point", srid=4326)
    return func.ST_SetSRID(func.ST_Point(lon, lat), 4326).cast(geo_point)


def _place_geometry() -> Any:
    geo_point = Geography(geometry_type="Point", srid=4326)
    return func.ST_SetSRID(
        func.ST_Point(
            models.PlaceObservation.longitude, models.PlaceObservation.latitude
        ),
        4326,
    ).cast(geo_point)


def _distance_to(center: Any) -> Any:
    return func.ST_Distance(_place_geometry(), center)


def _within_radius(center: Any, radius_m: float) -> Any:
    return func.ST_DWithin(_place_geometry(), center, radius_m)


def _base_select(*, distance: Any = None):
    fields = [models.Store, models.ProviderPlaceRef, models.PlaceObservation]
    if distance is not None:
        fields.append(distance.label("distance_m"))
    return select(*fields)


def _rows_for_store(session: Session, *, store_id: uuid.UUID):
    return list(
        session.execute(
            _base_select()
            .join(
                models.ProviderPlaceRef,
                models.Store.id == models.ProviderPlaceRef.store_id,
            )
            .join(
                models.PlaceObservation,
                models.PlaceObservation.ref_id == models.ProviderPlaceRef.id,
            )
            .where(models.Store.id == store_id)
        ).all()
    )


def _to_store_views(
    rows: list[Any],
    session: Session,
    *,
    when: datetime,
    limit: int | None = None,
) -> list[StoreView]:
    """허용 필터 → 매장 그룹 → 결정적 최신 → 거리 정렬 → (중복 제거 후) 제한."""
    allowed_cache: dict[
        tuple[uuid.UUID, str | None], tuple[bool, uuid.UUID | None]
    ] = {}
    grouped: dict[uuid.UUID, list[tuple[Any, ...]]] = {}
    for store, ref, obs, *rest in rows:
        allowed, policy_id = _allowed(
            session,
            allowed_cache,
            provider_id=ref.provider_id,
            dataset_identifier=obs.dataset_identifier,
            when=when,
        )
        if not allowed:
            continue
        distance_value = rest[0] if rest else None
        distance = None if distance_value is None else float(distance_value)
        grouped.setdefault(store.id, []).append(
            (
                distance if distance is not None else float("inf"),
                obs.collected_at,
                obs.batch_id,
                obs.id,
                ref,
                obs,
                policy_id,
            )
        )
    views: list[StoreView] = []
    for store_id, entries in grouped.items():
        best = max(entries, key=_latest_key)
        distance, _collected, _batch, _oid, ref, obs, policy_id = best
        views.append(
            StoreView(
                store_id=store_id,
                display_name=obs.display_name,
                address=obs.address,
                category=obs.category,
                latitude=obs.latitude,
                longitude=obs.longitude,
                distance_m=None if distance == float("inf") else distance,
                provider_stated_period=obs.provider_stated_period,
                dataset_identifier=obs.dataset_identifier,
                branch_name=obs.branch_name,
                policy_id=policy_id,
                source=obs.source,
                batch_id=obs.batch_id,
                collected_at=obs.collected_at,
                provider_refs=tuple(
                    sorted(
                        {
                            (entry[4].provider_id, entry[4].external_id)
                            for entry in entries
                        }
                    )
                ),
            )
        )
    views.sort(key=lambda view: (view.distance_m is None, view.distance_m or 0.0))
    if limit is not None:
        views = views[:limit]
    return views


def _latest_key(entry: tuple[Any, ...]) -> tuple[Any, ...]:
    # collected_at → batch_id → id: 전부 같을 수 없으므로 전순서 키.
    return (entry[1], entry[2], entry[3])


def find_stores_within(
    session: Session,
    *,
    center_latitude: float,
    center_longitude: float,
    radius_m: float,
    at: datetime | None = None,
    limit: int | None = None,
    category: str | None = None,
) -> list[StoreView]:
    """권한 확인된 최신 관측 기준 반경 내 매장(거리 오름차순, 매장 중복 제거).

    `limit` 는 매장 중복 제거·업종 필터 뒤에 적용한다. `at` 기본 현재 UTC.
    """
    lat = _finite(center_latitude, "center_latitude", -90.0, 90.0)
    lon = _finite(center_longitude, "center_longitude", -180.0, 180.0)
    radius = _finite(radius_m, "radius_m", 0.0, float("inf"))
    if radius <= 0:
        raise ValueError("radius_m must be > 0")
    when = _aware_utc(at, "at") if at is not None else datetime.now(UTC)
    if limit is not None and (
        isinstance(limit, bool) or not isinstance(limit, int) or limit < 1
    ):
        raise ValueError("limit must be a positive int or None")
    center = _center_geo(lon, lat)
    stmt = _base_select(distance=_distance_to(center))
    stmt = stmt.join(
        models.ProviderPlaceRef,
        models.Store.id == models.ProviderPlaceRef.store_id,
    ).join(
        models.PlaceObservation,
        models.PlaceObservation.ref_id == models.ProviderPlaceRef.id,
    )
    if category is not None:
        stmt = stmt.where(models.PlaceObservation.category == category)
    stmt = stmt.where(_within_radius(center, radius)).order_by(_distance_to(center))
    rows = list(session.execute(stmt).all())
    return _to_store_views(rows, session, when=when, limit=limit)


def get_store_view(
    session: Session,
    store_id: uuid.UUID,
    *,
    at: datetime | None = None,
) -> StoreView | None:
    """단일 매장의 조회 투영(허용된 최신 관측 기준). 권한/기간 미충족 시 None."""
    when = _aware_utc(at, "at") if at is not None else datetime.now(UTC)
    rows = _rows_for_store(session, store_id=store_id)
    views = _to_store_views(rows, session, when=when, limit=None)
    return views[0] if views else None

"""권리 확인 반경 조회 — 허용된 최신 관측의 읽기 전용 투영 (PART A.6).

`app.storage.service.StoreStorage`가 쓰기와 정책 게이트를 담당한다면, 이 모듈은
조회 쪽 최소 구조다. `stores.location`은 현재 저장 서비스가 채우지 않으므로
PostGIS 지리 연산은 권한이 확인된 `place_observations` 좌표(공급자 기준 WGS84
위도/경도, 도 단위)를 읽어서 수행한다. 동시에:

- 좌표는 WGS84 (경도, 위도) 순서로 `ST_Point`에 결합한다(순서 뒤바뀜 금지);
- 거리는 `geography` 기준 미터;
- 조회 시점(`at`, 기본 현재 UTC)에 `SERVICE_DISPLAY` 목적 허용이 유지되고
  유효기간 내인 관측만 포함한다(철회·만료 시 노출 제한);
- ref별 최신 허용 관측만 사용한다;
- 반환값에 관측·배치·정책·출처를 실어 추적 가능하게 한다.

읽기 전용: 어떤 행도 생성·변경·삭제하지 않는다. 실제 서비스 공급자의 검색/표시
권리 확인과 내부 개발/운영 검증 범위는 별도 판정이다(스토리지 권한이 표시 권한을
대체하지 않는다).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from geoalchemy2 import Geography
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.contracts.enums import PolicyPurpose
from app.db import models

__all__ = ["StoreView", "find_stores_within", "get_store_view"]

_DISPLAY = PolicyPurpose.SERVICE_DISPLAY.value


@dataclass(frozen=True, slots=True)
class StoreView:
    """한 매장의 조회 투영 — 내부 UUID + 권리 확인된 표시 정보 + 출처."""

    store_id: Any
    display_name: str | None
    address: str | None
    category: str | None
    latitude: float | None
    longitude: float | None
    distance_m: float | None  # geography ST_Distance(미터)
    provider_stated_period: str | None
    dataset_identifier: str | None
    branch_name: str | None
    policy_id: Any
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


def _allowed_latest_subquery(when: datetime):
    """조회 시점 기준 허용·유효 관측의 ref별 최신 (collected_at, ref_id)."""
    return (
        select(
            models.PlaceObservation.ref_id.label("rid"),
            func.max(models.PlaceObservation.collected_at).label("latest"),
        )
        .join(
            models.DataSourcePolicy,
            models.PlaceObservation.policy_id == models.DataSourcePolicy.id,
        )
        .join(
            models.DataSourcePolicyPurpose,
            models.DataSourcePolicyPurpose.policy_id == models.DataSourcePolicy.id,
        )
        .where(
            models.DataSourcePolicyPurpose.purpose == _DISPLAY,
            models.DataSourcePolicyPurpose.allowed.is_(True),
            or_(
                models.DataSourcePolicy.effective_from.is_(None),
                models.DataSourcePolicy.effective_from <= when,
            ),
            or_(
                models.DataSourcePolicy.effective_to.is_(None),
                models.DataSourcePolicy.effective_to > when,
            ),
        )
        .group_by(models.PlaceObservation.ref_id)
        .subquery()
    )


def _center_geo(lon: float, lat: float) -> Any:
    geo_point = Geography(geometry_type="Point", srid=4326)
    return func.ST_SetSRID(func.ST_Point(lon, lat), 4326).cast(geo_point)


def _rows_for_allowed_views(
    session: Session,
    *,
    when: datetime,
    store_id: Any,
) -> list[tuple[Any, Any, Any, Any]]:
    """지정 매장의 허용된 ref별 최신 관측 행들(표시 가능성 게이트 통과분만)."""
    allowed = _allowed_latest_subquery(when)
    stmt = (
        select(
            models.Store,
            models.ProviderPlaceRef,
            models.PlaceObservation,
            models.DataSourcePolicy,
        )
        .join(
            models.ProviderPlaceRef,
            models.Store.id == models.ProviderPlaceRef.store_id,
        )
        .join(
            models.PlaceObservation,
            models.PlaceObservation.ref_id == models.ProviderPlaceRef.id,
        )
        .join(
            models.DataSourcePolicy,
            models.PlaceObservation.policy_id == models.DataSourcePolicy.id,
        )
        .join(
            allowed,
            (allowed.c.rid == models.PlaceObservation.ref_id)
            & (allowed.c.latest == models.PlaceObservation.collected_at),
        )
        .where(models.Store.id == store_id)
    )
    return list(session.execute(stmt).all())


def find_stores_within(
    session: Session,
    *,
    center_latitude: float,
    center_longitude: float,
    radius_m: float,
    at: datetime | None = None,
    limit: int | None = None,
) -> list[StoreView]:
    """권한 확인된 최신 관측 기준 반경 내 매장(거리 오름차순, 매장 중복 제거)."""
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

    geo_point = Geography(geometry_type="Point", srid=4326)
    distance_m = func.ST_Distance(
        func.ST_SetSRID(
            func.ST_Point(
                models.PlaceObservation.longitude, models.PlaceObservation.latitude
            ),
            4326,
        ).cast(geo_point),
        _center_geo(lon, lat),
    )
    within = func.ST_DWithin(
        func.ST_SetSRID(
            func.ST_Point(
                models.PlaceObservation.longitude, models.PlaceObservation.latitude
            ),
            4326,
        ).cast(geo_point),
        _center_geo(lon, lat),
        radius,
    )
    allowed = _allowed_latest_subquery(when)
    stmt = (
        select(
            models.Store,
            models.ProviderPlaceRef,
            models.PlaceObservation,
            models.DataSourcePolicy,
            distance_m.label("distance_m"),
        )
        .join(
            models.ProviderPlaceRef,
            models.Store.id == models.ProviderPlaceRef.store_id,
        )
        .join(
            models.PlaceObservation,
            models.PlaceObservation.ref_id == models.ProviderPlaceRef.id,
        )
        .join(
            models.DataSourcePolicy,
            models.PlaceObservation.policy_id == models.DataSourcePolicy.id,
        )
        .join(
            allowed,
            (allowed.c.rid == models.PlaceObservation.ref_id)
            & (allowed.c.latest == models.PlaceObservation.collected_at),
        )
        .where(within)
        .order_by(distance_m)
    )
    if limit is not None:
        stmt = stmt.limit(limit)

    grouped: dict[Any, list[tuple[float, Any, Any, Any]]] = {}
    for store, ref, obs, policy, raw_distance in session.execute(stmt).all():
        distance_value = None if raw_distance is None else float(raw_distance)
        grouped.setdefault(store.id, []).append(
            (
                distance_value if distance_value is not None else float("inf"),
                ref,
                obs,
                policy,
            )
        )
    return sorted(
        (
            StoreView(
                store_id=store_uuid,
                display_name=best[2].display_name,
                address=best[2].address,
                category=best[2].category,
                latitude=best[2].latitude,
                longitude=best[2].longitude,
                distance_m=None if best[0] == float("inf") else best[0],
                provider_stated_period=best[2].provider_stated_period,
                dataset_identifier=best[2].dataset_identifier,
                branch_name=best[2].branch_name,
                policy_id=best[3].id,
                source=best[2].source,
                batch_id=best[2].batch_id,
                collected_at=best[2].collected_at,
                provider_refs=tuple(
                    sorted(
                        {(ref.provider_id, ref.external_id) for _, ref, _, _ in entries}
                    )
                ),
            )
            for store_uuid, entries in grouped.items()
            for best in [min(entries, key=lambda item: item[0])]
        ),
        key=lambda item: (item.distance_m is None, item.distance_m or 0.0),
    )


def get_store_view(
    session: Session,
    store_id: Any,
    *,
    at: datetime | None = None,
) -> StoreView | None:
    """단일 매장의 조회 투영(허용된 최신 관측 기준). 권한/기간 미충족 시 None."""
    when = _aware_utc(at, "at") if at is not None else datetime.now(UTC)
    rows = _rows_for_allowed_views(session, when=when, store_id=store_id)
    if not rows:
        return None

    def _best(rows):
        return min(
            rows,
            key=lambda item: item[2].collected_at,  # type: ignore[attr-defined]
        )

    best = _best(rows)
    store, ref, obs, policy = best
    return StoreView(
        store_id=store.id,
        display_name=obs.display_name,
        address=obs.address,
        category=obs.category,
        latitude=obs.latitude,
        longitude=obs.longitude,
        distance_m=None,
        provider_stated_period=obs.provider_stated_period,
        dataset_identifier=obs.dataset_identifier,
        branch_name=obs.branch_name,
        policy_id=policy.id,
        source=obs.source,
        batch_id=obs.batch_id,
        collected_at=obs.collected_at,
        provider_refs=tuple(sorted({(ref.provider_id, ref.external_id)})),
    )

"""Development-only, read-only discount publication API.

The route is disabled unless ``4DDALLA_PROMOTIONS_API_ENABLED=1`` is set at
import time.  Responses are built from persisted ``PublicDiscountProjection``
snapshots; no OCR, LLM, crawler, validator or classifier runs in this request.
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
from app.promotion.repository import find_published_projection

router = APIRouter(prefix="/api/v1", tags=["promotions-dev"])

PROMOTIONS_API_ENABLED_ENV = "4DDALLA_PROMOTIONS_API_ENABLED"
_TRUTHY = frozenset({"1", "true", "yes", "on"})
_LIMIT_DEFAULT = 50
_LIMIT_MAX = 200


def promotions_api_enabled() -> bool:
    """The development discount endpoint is dark unless explicitly enabled."""
    return os.environ.get(PROMOTIONS_API_ENABLED_ENV, "").strip().lower() in _TRUTHY


def _radius_ok(value: int) -> int:
    if value not in (800, 1000):
        raise ValueError("unspecified")
    return value


def _limit_ok(value: int) -> int:
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not 1 <= value <= _LIMIT_MAX
    ):
        raise ValueError("unspecified")
    return value


def _center_ok(value: float) -> float:
    if not -90.0 <= value <= 90.0:
        raise ValueError("unspecified")
    return value


def _longitude_ok(value: float) -> float:
    if not -180.0 <= value <= 180.0:
        raise ValueError("unspecified")
    return value


def _check_list_query(
    center_latitude: float,
    center_longitude: float,
    radius_m: int,
    limit: int,
) -> None:
    if not -90.0 <= center_latitude <= 90.0:
        raise HTTPException(status_code=422, detail="unspecified")
    if not -180.0 <= center_longitude <= 180.0:
        raise HTTPException(status_code=422, detail="unspecified")
    if radius_m not in (800, 1000):
        raise HTTPException(status_code=422, detail="unspecified")
    if (
        isinstance(limit, bool)
        or not isinstance(limit, int)
        or not 1 <= limit <= _LIMIT_MAX
    ):
        raise HTTPException(status_code=422, detail="unspecified")


def _publication_payload(projection: dict[str, Any]) -> dict[str, Any]:
    """Keep only already-projection fields; never leak evidence or review data."""
    allowed_fields = {
        "store_id",
        "store_name",
        "latitude",
        "longitude",
        "category",
        "promotion_id",
        "title",
        "items",
        "list_price_krw",
        "sale_price_krw",
        "discount_percent",
        "discount_amount_krw",
        "start_at",
        "end_at",
        "period_status",
        "conditions",
        "time_windows",
        "applicability",
        "source_url",
        "verified_at",
        "publication_verified_at",
        "distance_m",
    }
    return {key: projection[key] for key in allowed_fields if key in projection}


def _store_group(projection: dict[str, Any]) -> dict[str, Any]:
    distance = projection.get("distance_m")
    return {
        "store_id": projection.get("store_id"),
        "store_name": projection.get("store_name"),
        "latitude": projection.get("latitude"),
        "longitude": projection.get("longitude"),
        "distance_m": None if distance is None else round(float(distance), 1),
        "promotions": [],
    }


@router.get("/promotions")
def list_promotions(
    center_latitude: Annotated[float, Query(ge=-90.0, le=90.0)],
    center_longitude: Annotated[float, Query(ge=-180.0, le=180.0)],
    radius_m: Annotated[int, AfterValidator(_radius_ok)] = 800,
    category: str | None = None,
    limit: Annotated[int, AfterValidator(_limit_ok)] = _LIMIT_DEFAULT,
    db: Session = Depends(get_db),  # noqa: B008 - FastAPI DI
) -> dict[str, Any]:
    """Persisted confirmed/uncertain/upcoming discount projections."""
    _check_list_query(center_latitude, center_longitude, radius_m, limit)
    values = find_published_projection(
        db,
        center_latitude=center_latitude,
        center_longitude=center_longitude,
        radius_m=radius_m,
        category=category,
    )
    grouped: dict[UUID, dict[str, Any]] = {}
    ordered: list[dict[str, Any]] = []
    for value in values:
        store_id = value.get("store_id")
        if store_id is None:
            continue
        store = grouped.get(store_id)
        if store is None:
            if len(ordered) >= limit:
                break
            store = _store_group(value)
            store["store_id"] = store_id
            grouped[store_id] = store
            ordered.append(store)
        store["promotions"].append(_publication_payload(value))
    for store in ordered:
        store["promotions"] = sorted(
            store["promotions"], key=lambda item: str(item.get("promotion_id", ""))
        )
    return {
        "center": {"latitude": center_latitude, "longitude": center_longitude},
        "radius_m": radius_m,
        "stores": ordered,
        "count": sum(len(store["promotions"]) for store in ordered),
    }


@router.get("/promotions/stores/{store_id}")
def get_promotions_for_store(
    store_id: UUID,
    db: Session = Depends(get_db),  # noqa: B008 - FastAPI DI
) -> dict[str, Any]:
    if not db.scalar(select(models.Store.id).where(models.Store.id == store_id)):
        raise HTTPException(status_code=404, detail="not found")
    projections = find_published_projection(db, store_id=store_id)
    store_names = {projection.get("store_name") for projection in projections}
    return {
        "store_id": str(store_id),
        "store_name": next(iter(store_names), None),
        "promotions": [_publication_payload(projection) for projection in projections],
    }

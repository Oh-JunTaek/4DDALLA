"""Read-only brand-candidate aggregate scan for the service rm.

The scan is explicitly exploratory: it reports aggregate counts only and never
claims that any candidate has been registered or assigned to a brand.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from geoalchemy2 import Geography
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app.db import models
from app.db.engine import create_db_engine
from app.discovery.brand_candidates import BrandCandidateExplorer
from scripts.db_diag import _database_url, _load_compose_env

#: Seohyeon Station baseline used for the real store scan (LONG-RUN-03).
SERVICE_CENTER = (37.3851167, 127.1232944)


def _geography_point(longitude: float, latitude: float):
    return (
        func.ST_SetSRID(func.ST_Point(longitude, latitude), 4326)
        .cast(Geography(geometry_type="Point", srid=4326))
    )


def _stores_in_radius(session: Session, latitude: float, longitude: float, radius: int) -> int:
    return int(
        session.scalar(
            select(func.count(func.distinct(models.Store.id)))
            .select_from(models.Store)
            .join(
                models.ProviderPlaceRef,
                models.Store.id == models.ProviderPlaceRef.store_id,
            )
            .join(
                models.PlaceObservation,
                models.PlaceObservation.ref_id == models.ProviderPlaceRef.id,
            )
            .where(
                func.ST_DWithin(
                    _geography_point(
                        models.PlaceObservation.longitude,
                        models.PlaceObservation.latitude,
                    ),
                    _geography_point(longitude, latitude),
                    radius,
                )
            )
        )
        or 0
    )


def _scan(radius_m: int) -> dict[str, int]:
    center_latitude, center_longitude = SERVICE_CENTER
    values = _load_compose_env(Path("docker/.env"))
    url = _database_url(values)
    engine = create_db_engine(url)
    try:
        with engine.connect() as connection:
            connection = connection.execution_options(isolation_level="AUTOCOMMIT")
            connection.exec_driver_sql("BEGIN TRANSACTION READ ONLY")
            try:
                session = Session(bind=connection)
                try:
                    total = _stores_in_radius(
                        session, center_latitude, center_longitude, radius_m
                    )
                    explorer = BrandCandidateExplorer(session)
                    groups, service_rows = explorer.load_observation_candidates(
                        center_latitude,
                        center_longitude,
                        radius_m,
                        service_only=True,
                    )
                finally:
                    session.close()

                service_store_ids = {row.store_id for row in service_rows}
                candidate_store_ids = {
                    store_id for group in groups for store_id in group.store_ids
                }
                group_presence: dict[str, int] = {}
                for group in groups:
                    for store_id in group.store_ids:
                        group_presence[store_id] = group_presence.get(store_id, 0) + 1
                multi_group_stores = sum(
                    1 for count in group_presence.values() if count > 1
                )
                unmatched = service_store_ids - candidate_store_ids
                return {
                    "total_stores": total,
                    "service_target_stores": len(service_store_ids),
                    "brand_candidate_groups": len(groups),
                    "candidate_store_count": len(candidate_store_ids),
                    "multi_group_store_count": multi_group_stores,
                    "unidentified_service_stores": len(unmatched),
                }
            finally:
                connection.exec_driver_sql("ROLLBACK")
    finally:
        engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--radius-m", type=int, choices=(800, 1000), default=800)
    args = parser.parse_args()

    try:
        summary = _scan(args.radius_m)
    except (OSError, RuntimeError, SQLAlchemyError, ValueError):
        print(
            "brand scan failed: database access or configuration error",
            file=sys.stderr,
        )
        return 2

    labels = (
        ("total_stores", "total_stores"),
        ("service_target_stores", "service_target_stores"),
        ("brand_candidate_groups", "brand_candidate_groups"),
        ("candidate_store_count", "candidate_store_count"),
        ("multi_group_store_count", "multi_group_store_count"),
        ("unidentified_service_stores", "unidentified_service_stores"),
    )
    print(f"radius: {args.radius_m}m")
    for key, label in labels:
        print(f"{label}: {summary[key]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Read-only brand-candidate scan with an optional local review export.

The scan is explicitly exploratory: it reports aggregate counts by default and
never claims that any candidate has been registered or assigned to a brand.
When `--review-export` is supplied, a local CSV/HTML review sheet can be written
for the operator; row-level details are never printed to the terminal.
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
from app.discovery.brand_candidates import (
    BrandCandidateExplorer,
    CandidateGroup,
    StoreBrandDictionaryMatch,
    StoreCandidateRow,
    find_brand_dictionary_matches,
)
from app.discovery.brand_dictionary import INITIAL_BRAND_DICTIONARY
from app.discovery.brand_review import (
    DATA_HANDLING_NOTICE,
    ReviewExportError,
    build_review_records,
    review_export_path,
    write_review_csv,
    write_review_html,
)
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


def _dictionary_metrics(
    service_rows: list,
    token_candidate_store_ids: set[str],
    matches: list[StoreBrandDictionaryMatch],
) -> dict[str, int]:
    matched_store_ids = {entry.store_id for entry in matches}
    matched_brand_names = {
        match.brand_name for entry in matches for match in entry.matches
    }
    overlap_store_ids = matched_store_ids & token_candidate_store_ids
    dictionary_only_store_ids = matched_store_ids - token_candidate_store_ids
    unidentified_by_token = {
        row.store_id for row in service_rows if row.store_id not in token_candidate_store_ids
    }
    unidentified = unidentified_by_token - matched_store_ids
    return {
        "dictionary_brand_count": len(INITIAL_BRAND_DICTIONARY),
        "dictionary_matched_brand_count": len(matched_brand_names),
        "dictionary_candidate_store_count": len(matched_store_ids),
        "token_dictionary_overlap_store_count": len(overlap_store_ids),
        "dictionary_only_store_count": len(dictionary_only_store_ids),
        "dictionary_multi_brand_store_count": sum(
            1 for entry in matches if len(entry.matches) > 1
        ),
        "token_unmatched_service_store_count": len(unidentified_by_token),
        "unidentified_service_store_count": len(unidentified),
    }


def _scan_details(
    radius_m: int,
) -> tuple[
    dict[str, int],
    list[StoreCandidateRow],
    list[CandidateGroup],
    list[StoreBrandDictionaryMatch],
    set[str],
    set[str],
]:
    """Run the read-only scan and return the data needed for review exports."""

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
                store_mappings = [
                    {"store_id": row.store_id, "display_name": row.name}
                    for row in service_rows
                ]
                matches = find_brand_dictionary_matches(
                    store_mappings, INITIAL_BRAND_DICTIONARY
                )
                dictionary_metrics = _dictionary_metrics(
                    service_rows, candidate_store_ids, matches
                )
                ambiguous_ids = {
                    row.store_id
                    for group in groups
                    if group.ambiguous
                    for row in group.candidates
                }
                conflict_ids = {
                    store_id
                    for store_id, count in group_presence.items()
                    if count > 1
                }
                summary = {
                    "total_stores": total,
                    "service_target_stores": len(service_store_ids),
                    "token_candidate_group_count": len(groups),
                    "token_candidate_store_count": len(candidate_store_ids),
                    "token_multi_group_store_count": multi_group_stores,
                    "token_unmatched_service_store_count": len(unmatched),
                }
                summary.update(dictionary_metrics)
                return (
                    summary,
                    service_rows,
                    groups,
                    matches,
                    ambiguous_ids,
                    conflict_ids,
                )
            finally:
                connection.exec_driver_sql("ROLLBACK")
    finally:
        engine.dispose()


def _scan(radius_m: int) -> dict[str, int]:
    return _scan_details(radius_m)[0]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--radius-m", type=int, choices=(800, 1000), default=800)
    parser.add_argument(
        "--review-export",
        metavar="PATH",
        help="write a local review CSV/HTML; rows are never printed",
    )
    parser.add_argument(
        "--review-format",
        choices=("csv", "html"),
        default="csv",
        help="review export format (default: csv)",
    )
    parser.add_argument(
        "--review-overwrite",
        action="store_true",
        help="replace an existing local review file",
    )
    args = parser.parse_args()

    review_records = None
    try:
        if args.review_export:
            export_path = review_export_path(
                args.review_export,
                allowed_dir=_ROOT / "brand-review",
                overwrite=args.review_overwrite,
            )
            print(DATA_HANDLING_NOTICE, file=sys.stderr)
            (
                summary,
                service_rows,
                _groups,
                matches,
                ambiguous_ids,
                conflict_ids,
            ) = _scan_details(args.radius_m)
            review_records = build_review_records(
                service_rows,
                matches,
                brand_dictionary=INITIAL_BRAND_DICTIONARY,
                ambiguous_store_ids=ambiguous_ids,
                conflict_store_ids=conflict_ids,
            )
            if args.review_format == "html":
                write_review_html(
                    review_records,
                    export_path,
                    allowed_dir=Path(_ROOT / "brand-review"),
                    overwrite=args.review_overwrite,
                )
            else:
                write_review_csv(
                    review_records,
                    export_path,
                    allowed_dir=Path(_ROOT / "brand-review"),
                    overwrite=args.review_overwrite,
                )
        else:
            summary = _scan(args.radius_m)
    except FileExistsError:
        print(
            "already exists; refusing to overwrite review export",
            file=sys.stderr,
        )
        return 2
    except ReviewExportError as error:
        print(f"review export rejected: {error}", file=sys.stderr)
        return 2
    except (OSError, RuntimeError, SQLAlchemyError, ValueError):
        print(
            "brand scan failed: database access or configuration error",
            file=sys.stderr,
        )
        return 2

    labels = (
        ("total_stores", "total_stores"),
        ("service_target_stores", "service_target_stores"),
        ("token_candidate_group_count", "brand_candidate_groups"),
        ("token_candidate_store_count", "candidate_store_count"),
        ("token_multi_group_store_count", "multi_group_store_count"),
        ("token_unmatched_service_store_count", "unidentified_token_stores"),
        ("dictionary_brand_count", "dictionary_brand_count"),
        ("dictionary_matched_brand_count", "dictionary_matched_brand_count"),
        ("dictionary_candidate_store_count", "dictionary_candidate_store_count"),
        ("token_dictionary_overlap_store_count", "token_dictionary_overlap_store_count"),
        ("dictionary_only_store_count", "dictionary_only_store_count"),
        ("dictionary_multi_brand_store_count", "dictionary_multi_brand_store_count"),
        ("unidentified_service_store_count", "unidentified_after_dictionary_stores"),
    )
    print(f"radius: {args.radius_m}m")
    for key, label in labels:
        print(f"{label}: {summary[key]}")
    if review_records is not None:
        print(f"review candidate records: {len(review_records)}")
        print(
            "review export: "
            f"{export_path} (local file; do not commit or publish)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

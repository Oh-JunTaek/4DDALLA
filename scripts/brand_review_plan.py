"""Read-only builder for a store-brand linkage plan.

It reads an operator-edited review CSV, checks the referenced stores and existing
brand connections, and prints aggregate plan counts. Nothing is written to the
database and no review status is imported implicitly.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app.db.engine import create_db_engine
from app.discovery.review_links import (
    build_link_plan,
    load_store_ids,
    load_store_links,
    parse_review_csv,
)
from scripts.db_diag import _database_url, _load_compose_env


def _load_or_read(review_csv: str) -> tuple[list[Any], dict[str, Any], dict[str, Any]]:
    """Read review rows and query store state in a read-only transaction."""
    entries = parse_review_csv(review_csv)
    values = _load_compose_env(Path("docker/.env"))
    engine = create_db_engine(_database_url(values))
    try:
        with engine.connect() as connection:
            connection = connection.execution_options(isolation_level="AUTOCOMMIT")
            connection.exec_driver_sql("BEGIN TRANSACTION READ ONLY")
            try:
                session = Session(bind=connection)
                try:
                    store_ids = load_store_ids(session)
                    links = load_store_links(session)
                finally:
                    session.close()
            finally:
                connection.exec_driver_sql("ROLLBACK")
    finally:
        engine.dispose()
    return entries, store_ids, links


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--review-csv",
        required=True,
        help="operator-edited review CSV under the local review directory",
    )
    args = parser.parse_args()

    try:
        entries, store_ids, links = _load_or_read(args.review_csv)
        plan = build_link_plan(entries, store_ids=store_ids, existing_links=links)
    except (OSError, RuntimeError, SQLAlchemyError, ValueError):
        print(
            "link plan failed: review file or database configuration error",
            file=sys.stderr,
        )
        return 2

    summary = plan.summary
    print(f"review rows read: {summary.total_rows}")
    print(f"approved: {summary.approved}")
    print(f"plannable approved: {summary.plannable_approved}")
    print(f"approved but blocked: {summary.blocked_approved}")
    print(f"pending: {summary.pending}")
    print(f"on hold: {summary.on_hold}")
    print(f"rejected: {summary.rejected}")
    print(f"unrecognized decisions: {summary.unrecognized}")
    print(f"missing approval evidence: {summary.missing_evidence}")
    print(f"missing stores: {summary.missing_store}")
    print(f"existing linked rows: {summary.existing_linked_rows}")
    print(f"stores with conflicting approvals: {summary.conflicting_stores}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
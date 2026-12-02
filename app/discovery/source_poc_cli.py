"""CLI for local source registration, review, inspection and dry-run."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence

from sqlalchemy.orm import Session

from app.contracts.enums import PolicyPurpose
from app.db.config import get_database_url
from app.db.engine import create_db_engine
from app.discovery.source_poc import (
    PocError,
    dry_run,
    inspect_source,
    list_sources,
    register_source,
    review_source,
)

DEFAULT_PURPOSES = (
    PolicyPurpose.COLLECTION,
    PolicyPurpose.STORAGE,
    PolicyPurpose.PROCESSING,
    PolicyPurpose.INTERNAL_ANALYSIS,
    PolicyPurpose.SERVICE_DISPLAY,
)


def _print(obj: object) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="source-poc")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("register")
    p.add_argument("--url", required=True)
    p.add_argument("--channel-type", default="official_homepage")
    p.add_argument("--method", default="HTML")
    p.add_argument("--brand-id")
    p.add_argument("--store-id")
    p.add_argument("--evidence-ref")

    p = sub.add_parser("review")
    p.add_argument("--source-id", required=True)
    p.add_argument("--verified", action="store_true")
    p.add_argument(
        "--collection",
        choices=["ALLOWED", "RESTRICTED", "UNKNOWN"],
        default="UNKNOWN",
    )
    p.add_argument("--purpose", action="append")
    p.add_argument("--evidence-ref")
    p.add_argument("--decided-by")

    p = sub.add_parser("list")
    p.add_argument("--brand-id")
    p.add_argument("--store-id")

    p = sub.add_parser("inspect")
    p.add_argument("--source-id", required=True)
    p.add_argument("--request-budget", type=int, default=1)

    p = sub.add_parser("dry-run")
    p.add_argument("--source-id", required=True)
    p.add_argument("--request-budget", type=int, default=1)
    p.add_argument("--execution-key")

    p = sub.add_parser("collect-once")
    p.add_argument("--source-id", required=True)
    p.add_argument("--worker-id", default="local-worker")
    p.add_argument("--request-budget", type=int, default=1)
    p.add_argument("--execution-key")
    return parser


class PocStore:
    def __init__(self, session: Session) -> None:
        self.session = session

    def run(self, args: argparse.Namespace) -> int:
        try:
            if args.command == "register":
                result = register_source(
                    self.session,
                    url=args.url,
                    channel_type=args.channel_type,
                    brand_id=args.brand_id,
                    store_id=args.store_id,
                    evidence_ref=args.evidence_ref,
                )
                self.session.commit()
                _print(result.__dict__)
                return 0

            if args.command == "review":
                purposes = tuple(args.purpose) or DEFAULT_PURPOSES
                result = review_source(
                    self.session,
                    source_id=args.source_id,
                    verified=args.verified,
                    collection_permission=args.collection,
                    purposes=purposes,
                    evidence_ref=args.evidence_ref,
                    decided_by=args.decided_by,
                )
                self.session.commit()
                _print(result.__dict__)
                return 0

            if args.command == "list":
                rows = list_sources(
                    self.session,
                    brand_id=args.brand_id,
                    store_id=args.store_id,
                )
                _print([item.__dict__ for item in rows])
                return 0

            if args.command == "inspect":
                inspected = inspect_source(
                    self.session,
                    source_id=args.source_id,
                    request_budget=args.request_budget,
                )
                _print(inspected.__dict__)
                return 0 if not inspected.missing else 2

            if args.command == "dry-run":
                plan = dry_run(
                    self.session,
                    source_id=args.source_id,
                    request_budget=args.request_budget,
                    execution_key=args.execution_key,
                )
                _print(plan.__dict__)
                return 0 if plan.allowed else 2

            if args.command == "collect-once":
                _print(
                    {"error": "collect-once is not wired to a fetcher in this revision"}
                )
                return 2
            return 2
        except PocError as exc:
            _print({"error": str(exc)})
            return 2
        except Exception as exc:  # noqa: BLE001 - keep CLI output non-secret
            print(
                f"unexpected {type(exc).__name__}; internal detail withheld",
                file=sys.stderr,
            )
            return 1


parser = _build_parser()


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    database_url = get_database_url()
    engine = create_db_engine(database_url)
    session = Session(engine)
    try:
        return PocStore(session).run(args)
    finally:
        session.close()
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())

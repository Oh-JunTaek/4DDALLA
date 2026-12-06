"""CLI for local source registration, review, inspection, dry-run and safe collection."""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from collections.abc import Sequence
from enum import Enum
from uuid import UUID

from sqlalchemy.orm import Session

from app.contracts.enums import PolicyPurpose
from app.db import models
from app.db.config import get_database_url
from app.db.engine import create_db_engine
from app.discovery import FetchedContent, SyntheticContentSource
from app.discovery.live_source import collect_approved_live_source
from app.discovery.source_poc import (
    PocError,
    collect_once,
    dry_run,
    inspect_source,
    list_sources,
    register_source,
    review_source,
)


def _serialize(value: object) -> object:
    if dataclasses.is_dataclass(value):
        return {
            field.name: _serialize(getattr(value, field.name))
            for field in dataclasses.fields(value)
        }
    if isinstance(value, dict):
        return {str(key): _serialize(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serialize(item) for item in value]
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, UUID):
        return str(value)
    return value


def _print(obj: object) -> None:
    payload = _serialize(obj)
    try:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    except (TypeError, ValueError, UnicodeError) as exc:
        print(f"unable to serialize result: {exc}", file=sys.stderr)


def _parse_purpose(raw: str) -> tuple[PolicyPurpose, bool]:
    name, separator, value = raw.partition("=")
    try:
        purpose = PolicyPurpose(name.strip())
    except ValueError as exc:
        raise PocError(f"unknown purpose: {name.strip() or '<blank>'}") from exc
    if not separator:
        return purpose, True
    normalized = value.strip().upper()
    if normalized in {"ALLOWED", "GRANT", "TRUE"}:
        return purpose, True
    if normalized in {"DENIED", "RESTRICTED", "FALSE"}:
        return purpose, False
    raise PocError(f"purpose decision for {purpose.value} must be ALLOWED or DENIED")


def _purpose_decisions(args: argparse.Namespace) -> dict[PolicyPurpose, bool]:
    decisions: dict[PolicyPurpose, bool] = {}

    def store(raw: str, default_allowed: bool) -> None:
        if "=" in raw:
            purpose, allowed = _parse_purpose(raw)
        else:
            try:
                purpose = PolicyPurpose(raw.strip().upper())
            except ValueError as exc:
                raise PocError(f"unknown purpose: {raw.strip()}") from exc
            allowed = default_allowed
        decisions[purpose] = allowed

    for raw in getattr(args, "allow_purpose", None) or ():
        store(raw, True)
    for raw in getattr(args, "deny_purpose", None) or ():
        store(raw, False)
    for raw in getattr(args, "purpose", None) or ():
        store(raw, True)
    return decisions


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
    p.add_argument("--allow-purpose", action="append")
    p.add_argument("--deny-purpose", action="append")
    p.add_argument("--purpose", action="append", metavar="NAME=ALLOWED|DENIED")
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
    p.add_argument(
        "--synthetic-fetcher",
        action="store_true",
        help="run the CLI path with an in-memory synthetic response; never real network",
    )

    p = sub.add_parser("collect-live")
    p.add_argument("--source-id", required=True)
    p.add_argument("--worker-id", default="local-worker")
    p.add_argument("--request-budget", type=int, default=20)
    p.add_argument("--execution-key")
    p.add_argument(
        "--confirm-live-network",
        action="store_true",
        help="approve a real HTTP request for the reviewed source",
    )
    return parser


def _synthetic_fetcher(
    session: Session, source_id: str | UUID
) -> SyntheticContentSource:
    source = session.get(models.Source, _uuid_for_cli(source_id))
    if source is None:
        raise PocError("synthetic fetcher source does not exist")
    return SyntheticContentSource(
        [
            FetchedContent(
                url=source.canonical_url,
                content_type="text/html; charset=utf-8",
                body="<main><h1>Synthetic POC</h1><p>No real offer is represented.</p></main>",
            )
        ]
    )


def _uuid_for_cli(value: str | UUID) -> UUID:
    if isinstance(value, UUID):
        return value
    try:
        return UUID(str(value))
    except (AttributeError, TypeError, ValueError) as exc:
        raise PocError("invalid UUID value") from exc


class PocStore:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _emit(self, result: object) -> None:
        try:
            _print(result)
        except Exception as exc:  # noqa: BLE001 - output must not invalidate a committed write
            print(f"result serialization failed: {type(exc).__name__}", file=sys.stderr)

    def run(self, args: argparse.Namespace) -> int:
        try:
            if args.command == "register":
                result = register_source(
                    self.session,
                    url=args.url,
                    channel_type=args.channel_type,
                    method=args.method,
                    brand_id=args.brand_id,
                    store_id=args.store_id,
                    evidence_ref=args.evidence_ref,
                )
                self.session.commit()
                self._emit(result)
                return 0

            if args.command == "review":
                result = review_source(
                    self.session,
                    source_id=args.source_id,
                    verified=args.verified,
                    collection_permission=args.collection,
                    purpose_decisions=_purpose_decisions(args),
                    evidence_ref=args.evidence_ref,
                    decided_by=args.decided_by,
                )
                self.session.commit()
                self._emit(result)
                return 0

            if args.command == "list":
                rows = list_sources(
                    self.session,
                    brand_id=args.brand_id,
                    store_id=args.store_id,
                )
                self._emit(rows)
                return 0

            if args.command == "inspect":
                inspected = inspect_source(
                    self.session,
                    source_id=args.source_id,
                    request_budget=args.request_budget,
                )
                self._emit(inspected)
                return 0 if not inspected.missing else 2

            if args.command == "dry-run":
                plan = dry_run(
                    self.session,
                    source_id=args.source_id,
                    request_budget=args.request_budget,
                    execution_key=args.execution_key,
                )
                self._emit(plan)
                return 0 if plan.allowed else 2

            if args.command == "collect-live":
                if not getattr(args, "confirm_live_network", False):
                    self._emit(
                        {
                            "error": (
                                "live network collection is disabled; "
                                "pass --confirm-live-network to approve it"
                            )
                        }
                    )
                    return 2
                result = collect_approved_live_source(
                    self.session,
                    source_id=args.source_id,
                    worker_id=args.worker_id,
                    request_budget=args.request_budget,
                    execution_key=args.execution_key,
                    confirmed_live_network=True,
                )
                self.session.commit()
                self._emit(result)
                return 0 if result.issues == () else 1

            if args.command == "collect-once":
                if not getattr(args, "synthetic_fetcher", False):
                    self._emit(
                        {
                            "error": (
                                "no fetcher supplied; real network collection is disabled "
                                "and there is no implicit network path"
                            )
                        }
                    )
                    return 2
                fetcher = _synthetic_fetcher(self.session, args.source_id)
                result = collect_once(
                    self.session,
                    source_id=args.source_id,
                    worker_id=args.worker_id,
                    request_budget=args.request_budget,
                    execution_key=args.execution_key,
                    fetcher=fetcher,
                )
                self.session.commit()
                self._emit(result)
                return 0 if result.issues == () else 1
            return 2
        except PocError as exc:
            self._emit({"error": str(exc)})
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

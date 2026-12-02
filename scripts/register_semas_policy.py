"""Idempotent POC registration for the SEMAS provider and policy version.

The command is intentionally read-only unless ``--apply`` is supplied: the
default is a dry-run that prints what *would* be created. Existing rows are
never updated or deleted; re-running an applied script must not duplicate the
provider, policy, or purpose rows.
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.contracts.enums import PolicyPurpose
from app.db import models
from app.db.config import get_database_url
from app.db.engine import create_db_engine

DATASET_ID = "15012005"
PROVIDER_CODE = "semas"
PROVIDER_NAME = "소상공인시장진흥공단 상가(상권)정보"
POLICY_BASIS_URL = "https://www.data.go.kr/data/15012005/openapi.do"

# These are the purposes the POC is allowed to rely on. Negative rows are
# recorded explicitly: absence of evidence is not permission, and leaving the
# excluded purposes unstated could later be misread as tacit approval.
APPROVED_PURPOSES = (
    PolicyPurpose.COLLECTION,
    PolicyPurpose.STORAGE,
    PolicyPurpose.PROCESSING,
    PolicyPurpose.INTERNAL_ANALYSIS,
    PolicyPurpose.SERVICE_DISPLAY,
)
DENIED_PURPOSES = (
    PolicyPurpose.EXTERNAL_AI_TRANSFER,
    PolicyPurpose.REDISTRIBUTION,
    PolicyPurpose.COMMERCIAL_USE,
)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="write the provider/policy rows; the default is a dry-run",
    )
    parser.add_argument(
        "--checked-at",
        default=None,
        help="ISO-8601 policy check time (default: current UTC)",
    )
    parser.add_argument(
        "--provider-code",
        default=PROVIDER_CODE,
        help="provider code to register (default: semas)",
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    apply = bool(args.apply)
    try:
        checked_at = (
            datetime.fromisoformat(args.checked_at)
            if args.checked_at
            else datetime.now(UTC)
        )
    except ValueError:
        print("checked-at must be ISO-8601", file=sys.stderr)
        return 2
    if checked_at.tzinfo is None or checked_at.utcoffset() is None:
        print("checked-at must be timezone-aware", file=sys.stderr)
        return 2
    engine = create_db_engine(get_database_url())
    session = Session(engine)
    try:
        provider = session.scalar(
            select(models.DataSource).where(
                models.DataSource.provider_code == args.provider_code
            )
        )
        if provider is None:
            if not apply:
                # dry-run은 제공자 행이 없을 때 정책 조회의 FK를 단정하지 않고,
                # 실제로 실행됐다면 만들어질 두 단계만 정확히 보고한다.
                print(f"would create provider: {args.provider_code}")
                print("would create policy version 1 with explicit purpose decisions")
                session.rollback()
                return 0
            provider = models.DataSource(
                provider_code=args.provider_code,
                name=PROVIDER_NAME,
                status="ACTIVE",
                endpoint_base="https://apis.data.go.kr/B553077/api/open/sdsc2",
                contract_version="1.0.0",
                docs_checked_at=checked_at,
            )
            session.add(provider)
            session.flush()
            print(f"created provider: {provider.provider_code}")
        else:
            print(f"provider exists: {provider.provider_code} (unchanged)")

        policy = session.scalar(
            select(models.DataSourcePolicy).where(
                models.DataSourcePolicy.provider_id == provider.id,
                models.DataSourcePolicy.dataset_identifier == DATASET_ID,
                models.DataSourcePolicy.policy_version == 1,
            )
        )
        if policy is None:
            if apply:
                policy = models.DataSourcePolicy(
                    provider_id=provider.id,
                    dataset_identifier=DATASET_ID,
                    policy_version=1,
                    basis_url=POLICY_BASIS_URL,
                    checked_at=checked_at,
                    retention="POC internal use; retained for product research",
                )
                session.add(policy)
                session.flush()
                for purpose in (*APPROVED_PURPOSES, *DENIED_PURPOSES):
                    session.add(
                        models.DataSourcePolicyPurpose(
                            policy_id=policy.id,
                            purpose=purpose.value,
                            allowed=purpose in APPROVED_PURPOSES,
                            note="registered by idempotent POC bootstrap",
                        )
                    )
                session.flush()
                print("created policy version 1 with explicit purpose decisions")
            else:
                print("would create policy version 1 with explicit purpose decisions")
        else:
            print(
                "policy version 1 exists; existing decisions were not changed "
                f"(id={policy.id})"
            )
        if apply:
            session.commit()
            print("committed registration")
        else:
            session.rollback()
            print("dry-run: no changes were written")
    finally:
        session.close()
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())

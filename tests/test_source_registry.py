"""Live-column tests for source registration and review.

Only synthetic URLs are used; the test never contacts the web. Writes are
rolled back by the session teardown. The file is a continuation of the existing
source-monitor/registry tests; it uses no test-scoped mutable globals.
"""

from __future__ import annotations

import os
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.contracts.enums import (
    CollectionPermissionStatus,
    SourceIdentityStatus,
)
from app.db import models
from app.db.engine import create_db_engine
from app.discovery.source_registry import create_monitor_job

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()


@pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
def test_registered_source_is_review_gated_and_monitored_once() -> None:
    engine = create_db_engine(DATABASE_URL)
    session = Session(engine)
    try:
        brand = models.Brand(canonical_name="Synthetic Source Brand " + uuid4().hex)
        session.add(brand)
        session.flush()
        source = models.Source(
            channel_type="official_homepage",
            canonical_url="https://example.invalid/synthetic-homepage",
            collection_permission=CollectionPermissionStatus.UNKNOWN.value,
            permitted_method=None,
        )
        session.add(source)
        session.flush()
        session.add(
            models.SourceLink(
                source_id=source.id,
                brand_id=brand.id,
                identity_status=SourceIdentityStatus.REVIEW_REQUIRED.value,
            )
        )
        session.flush()

        with pytest.raises(ValueError):
            create_monitor_job(session, source.id)

        source.collection_permission = CollectionPermissionStatus.ALLOWED.value
        link = session.scalar(
            select(models.SourceLink).where(models.SourceLink.source_id == source.id)
        )
        assert link is not None
        link.identity_status = SourceIdentityStatus.VERIFIED.value
        session.flush()

        job = create_monitor_job(session, source.id)
        assert job.job_type == "source_monitor"
        assert job.payload["source_id"] == str(source.id)
        assert job.status == "PENDING"
        duplicate = create_monitor_job(session, source.id)
        assert duplicate.id == job.id
        next_round = create_monitor_job(
            session,
            source.id,
            request_budget=2,
            execution_key="scheduled-round-2",
        )
        assert next_round.id != job.id
        assert next_round.payload["execution_key"] == "scheduled-round-2"
        assert (
            create_monitor_job(
                session,
                source.id,
                request_budget=2,
                execution_key="scheduled-round-2",
            ).id
            == next_round.id
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(models.CollectionJob)
                .where(models.CollectionJob.idempotency_key == job.idempotency_key)
            )
            == 1
        )
    finally:
        session.rollback()
        session.close()
        engine.dispose()

"""DB-backed tests for the source-monitor worker adapter.

Only synthetic content and reserved test URLs are used; no network request is
opened.  Writes are rolled back by the session teardown.
"""

from __future__ import annotations

import os
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.contracts.enums import (
    CollectionPermissionStatus,
    ExecutionStatus,
    SourceIdentityStatus,
)
from app.db import models
from app.db.engine import create_db_engine
from app.discovery import FetchedContent, SyntheticContentSource
from app.discovery.collection_worker import process_collection_job
from app.discovery.source_registry import create_monitor_job
from app.promotion.queue import JobQueue

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()


def _seed_source(
    session: Session,
    *,
    permission: CollectionPermissionStatus,
) -> models.Source:
    brand = models.Brand(canonical_name="Synthetic Worker Brand " + uuid4().hex)
    session.add(brand)
    session.flush()
    source = models.Source(
        channel_type="official_homepage",
        canonical_url="https://example.invalid/synthetic-offer",
        collection_permission=permission.value,
        permitted_method="HTML",
    )
    session.add(source)
    session.flush()
    session.add(
        models.SourceLink(
            source_id=source.id,
            brand_id=brand.id,
            identity_status=SourceIdentityStatus.VERIFIED.value,
        )
    )
    session.flush()
    return source


@pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
def test_worker_collects_and_persists_a_new_content_version() -> None:
    engine = create_db_engine(DATABASE_URL)
    session = Session(engine)
    try:
        brand = models.Brand(canonical_name="Synthetic Worker Brand " + uuid4().hex)
        session.add(brand)
        session.flush()
        source = models.Source(
            channel_type="official_homepage",
            canonical_url="https://example.invalid/synthetic-offer",
            collection_permission=CollectionPermissionStatus.ALLOWED.value,
            permitted_method="HTML",
        )
        session.add(source)
        session.flush()
        session.add(
            models.SourceLink(
                source_id=source.id,
                brand_id=brand.id,
                identity_status=SourceIdentityStatus.VERIFIED.value,
            )
        )
        session.flush()

        first_body = "<main><h1>Synthetic Latte</h1><p>Second cup 500 won</p></main>"
        job = create_monitor_job(session, source.id)
        fetcher = SyntheticContentSource(
            [
                FetchedContent(
                    url=source.canonical_url,
                    content_type="text/html; charset=utf-8",
                    body=first_body,
                )
            ]
        )
        claimed = JobQueue(session).claim("worker-1")
        assert claimed is not None
        assert claimed.id == job.id

        result = process_collection_job(session, job.id, "worker-1", fetcher=fetcher)
        assert result is not None
        assert result.status is ExecutionStatus.SUCCESS
        assert result.change_type.value == "NEW"

        session.expire_all()
        job = session.get(models.CollectionJob, job.id)
        assert job is not None and job.status == "SUCCEEDED"
        assert job.last_error_code is None

        version = session.scalar(
            select(models.ContentVersion)
            .join(
                models.SourceContent,
                models.SourceContent.id == models.ContentVersion.source_content_id,
            )
            .where(models.SourceContent.source_id == source.id)
        )
        assert version is not None
        assert version.version_number == 1
        assert len(version.content_hash) == 64

        block = session.scalar(
            select(models.ContentBlock).where(
                models.ContentBlock.content_version_id == version.id
            )
        )
        assert block is not None
        assert (
            block.block_text
            == "<main><h1>Synthetic Latte</h1><p>Second cup 500 won</p></main>"
        )

        access = session.scalar(select(models.ContentAccessEvent))
        assert access is not None
        assert access.content_version_id == version.id
        assert access.purpose == "PROCESSING"

        checkpoint = session.scalar(select(models.SourceCheckpoint))
        assert checkpoint is not None
        assert checkpoint.source_id == source.id
        assert checkpoint.change_type == "NEW"
        assert checkpoint.content_hash == version.content_hash

        extraction_job = session.scalar(
            select(models.CollectionJob).where(
                models.CollectionJob.job_type == "promotion.extract"
            )
        )
        assert extraction_job is not None
        assert extraction_job.payload["content_version_id"] == str(version.id)
    finally:
        session.rollback()
        session.close()
        engine.dispose()


@pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
def test_worker_blocks_unpermitted_source_before_fetching() -> None:
    engine = create_db_engine(DATABASE_URL)
    session = Session(engine)
    try:
        brand = models.Brand(canonical_name="Synthetic Worker Brand " + uuid4().hex)
        session.add(brand)
        session.flush()
        source = models.Source(
            channel_type="official_homepage",
            canonical_url="https://example.invalid/synthetic-offer",
            collection_permission=CollectionPermissionStatus.UNKNOWN.value,
            permitted_method="HTML",
        )
        session.add(source)
        session.flush()
        session.add(
            models.SourceLink(
                source_id=source.id,
                brand_id=brand.id,
                identity_status=SourceIdentityStatus.VERIFIED.value,
            )
        )
        session.flush()
        driver = JobQueue(session)
        job = driver.enqueue(
            job_type="source_monitor",
            idempotency_key="source_monitor:permission-block-test",
            payload={
                "source_id": str(source.id),
                "url": source.canonical_url,
                "channel_type": source.channel_type,
                "request_budget": 1,
            },
        )
        claimed = driver.claim("worker-2")
        assert claimed is not None

        fetcher = SyntheticContentSource(
            [
                FetchedContent(
                    url=source.canonical_url,
                    content_type="text/html",
                    body="<p>sensitive</p>",
                )
            ]
        )
        result = process_collection_job(session, job.id, "worker-2", fetcher=fetcher)

        assert fetcher.requests == []
        assert result is None
        session.expire_all()
        stored_job = session.get(models.CollectionJob, job.id)
        assert stored_job is not None
        assert stored_job.status == "PERMISSION_BLOCKED"
        assert stored_job.last_error_code == "collection.permission_denied"
        assert (
            session.scalar(
                select(func.count()).select_from(
                    models.ContentVersion,
                )
            )
            == 0
        )
    finally:
        session.rollback()
        session.close()
        engine.dispose()

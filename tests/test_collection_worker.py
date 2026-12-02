"""DB-backed tests for the source-monitor worker adapter."""

from __future__ import annotations

import os
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.contracts.enums import (
    CollectionPermissionStatus,
    ExecutionStatus,
    PolicyPurpose,
    SourceIdentityStatus,
)
from app.db import models
from app.db.engine import create_db_engine
from app.discovery import FetchedContent, SyntheticContentSource
from app.discovery.collection_worker import process_collection_job
from app.discovery.source_registry import (
    create_monitor_job,
    grant_source_purpose,
)
from app.promotion.queue import JobQueue

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()


def _seed_source(
    session: Session,
    *,
    permission: CollectionPermissionStatus = CollectionPermissionStatus.ALLOWED,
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


Call = models.CollectionJob


@pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
def test_worker_collects_and_persists_a_new_content_version() -> None:
    engine = create_db_engine(DATABASE_URL)
    session = Session(engine)
    try:
        source = _seed_source(session)
        grant_source_purpose(
            session,
            source.id,
            purpose=PolicyPurpose.STORAGE,
            evidence_ref="synthetic:storage-grant",
            decided_by="synthetic operator",
        )
        body = "<main><h1>Synthetic Latte</h1><p>Second cup 500 won</p></main>"
        fetcher = SyntheticContentSource(
            [
                FetchedContent(
                    url=source.canonical_url,
                    content_type="text/html; charset=utf-8",
                    body=body,
                )
            ]
        )
        job = create_monitor_job(session, source.id)
        claimed = JobQueue(session).claim("worker-1")
        assert claimed is not None and claimed.id == job.id
        result = process_collection_job(session, job.id, "worker-1", fetcher=fetcher)
        assert result is not None
        assert result.status is ExecutionStatus.SUCCESS
        assert result.change_type.value == "NEW"
        session.expire_all()
        stored_job = session.get(models.CollectionJob, job.id)
        assert stored_job is not None and stored_job.status == "SUCCEEDED"
        assert stored_job.last_error_code is None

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
        assert block is not None and block.block_text == body
        checkpoint = session.scalar(select(models.SourceCheckpoint))
        assert (
            checkpoint is not None and checkpoint.content_hash == version.content_hash
        )
        extraction = session.scalar(
            select(models.CollectionJob).where(
                models.CollectionJob.job_type == "promotion.extract"
            )
        )
        assert extraction is not None
        assert extraction.idempotency_key == f"extraction:{version.id}"
    finally:
        session.rollback()
        session.close()
        engine.dispose()


@pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
def test_worker_returns_unchanged_without_replaying_versions() -> None:
    engine = create_db_engine(DATABASE_URL)
    session = Session(engine)
    try:
        source = _seed_source(session)
        grant_source_purpose(session, source.id, purpose=PolicyPurpose.STORAGE)
        body = "<main><h1>Synthetic Latte</h1><p>Second cup 500 won</p></main>"
        first = create_monitor_job(session, source.id, execution_key="round-1")
        first_claim = JobQueue(session).claim("worker-1")
        assert first_claim is not None and first_claim.id == first.id
        first_result = process_collection_job(
            session,
            first.id,
            "worker-1",
            fetcher=SyntheticContentSource(
                [
                    FetchedContent(
                        url=source.canonical_url, content_type="text/html", body=body
                    )
                ]
            ),
        )
        assert (
            first_result is not None and first_result.status is ExecutionStatus.SUCCESS
        )
        extraction_job = session.scalar(
            select(models.CollectionJob).where(
                models.CollectionJob.job_type == "promotion.extract"
            )
        )
        assert extraction_job is not None
        session.delete(extraction_job)
        session.flush()

        second = create_monitor_job(session, source.id, execution_key="round-2")
        second_claim = JobQueue(session).claim("worker-2")
        assert second_claim is not None and second_claim.id == second.id
        second_result = process_collection_job(
            session,
            second.id,
            "worker-2",
            fetcher=SyntheticContentSource(
                [
                    FetchedContent(
                        url=source.canonical_url, content_type="text/html", body=body
                    )
                ]
            ),
        )
        assert second_result is not None
        assert second_result.status is ExecutionStatus.UNCHANGED
        assert second_result.requires_extraction is False

        version_count = session.scalar(
            select(func.count())
            .select_from(models.ContentVersion)
            .join(
                models.SourceContent,
                models.SourceContent.id == models.ContentVersion.source_content_id,
            )
            .where(models.SourceContent.source_id == source.id)
        )
        assert version_count == 1
        extraction_count = session.scalar(
            select(func.count())
            .select_from(models.CollectionJob)
            .where(models.CollectionJob.job_type == "promotion.extract")
        )
        assert extraction_count == 0
    finally:
        session.rollback()
        session.close()
        engine.dispose()

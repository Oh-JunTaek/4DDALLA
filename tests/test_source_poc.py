"""Integration tests for local official-source POC and distinct purpose grants."""

from __future__ import annotations

import os
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.contracts.enums import PolicyPurpose
from app.db import models
from app.db.engine import create_db_engine
from app.discovery import FetchedContent, SyntheticContentSource
from app.discovery.providers import ProviderExecutionError
from app.discovery.source_poc import (
    PocError,
    collect_once,
    dry_run,
    inspect_source,
    list_sources,
    register_source,
    review_source,
)
from app.discovery.source_registry import resolve_source_purposes
from app.promotion.queue import JobQueue

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
URL_A = "https://example.invalid/synthetic-poc-a"


def _seed(session: Session) -> models.Brand:
    brand = models.Brand(canonical_name="POC " + uuid4().hex)
    session.add(brand)
    session.flush()
    return brand


def _source_version_count(session: Session, source_id: str) -> int:
    return (
        session.scalar(
            select(func.count())
            .select_from(models.ContentVersion)
            .join(
                models.SourceContent,
                models.ContentVersion.source_content_id == models.SourceContent.id,
            )
            .where(models.SourceContent.source_id == UUID(source_id))
        )
        or 0
    )


def _latest_version(session: Session, source_id: str) -> models.ContentVersion | None:
    return session.scalar(
        select(models.ContentVersion)
        .join(
            models.SourceContent,
            models.ContentVersion.source_content_id == models.SourceContent.id,
        )
        .where(models.SourceContent.source_id == UUID(source_id))
        .order_by(models.ContentVersion.version_number.desc())
        .limit(1)
    )


class _FailingSyntheticSource:
    def fetch(self, request: object) -> object:
        raise ProviderExecutionError(
            "synthetic upstream unavailable",
            provider_id="synthetic-content",
            error_code="transport.unavailable",
            retryable=False,
        )


@pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
def test_register_review_dry_run_and_collect() -> None:
    engine = create_db_engine(DATABASE_URL)
    session = Session(engine)
    try:
        brand = _seed(session)
        registered = register_source(
            session,
            url=URL_A,
            channel_type="official_homepage",
            brand_id=str(brand.id),
            evidence_ref="manual-source-review",
        )
        assert registered.identity_status == "REVIEW_REQUIRED"
        assert registered.collection_permission == "UNKNOWN"
        assert inspect_source(session, source_id=registered.source_id).missing
        assert not dry_run(session, source_id=registered.source_id).allowed

        reviewed = review_source(
            session,
            source_id=registered.source_id,
            verified=True,
            collection_permission="ALLOWED",
            purposes=("COLLECTION", "STORAGE", "PROCESSING"),
            evidence_ref="manual-review",
        )
        assert reviewed.identity_status == "VERIFIED"
        assert reviewed.collection_permission == "ALLOWED"
        assert dry_run(session, source_id=registered.source_id).allowed
        rows = list_sources(session, brand_id=str(brand.id))
        assert len(rows) == 1
        assert rows[0].source_id == registered.source_id

        fetcher = SyntheticContentSource(
            [
                FetchedContent(
                    url=URL_A,
                    content_type="text/html; charset=utf-8",
                    body="<main><h1>Synthetic Latte</h1><p>Single cup 5,000 won</p></main>",
                )
            ]
        )
        result = collect_once(
            session,
            source_id=registered.source_id,
            worker_id="cli-worker",
            request_budget=1,
            fetcher=fetcher,
        )
        assert result.status == "SUCCESS"
        assert result.version_id is not None
        assert result.extraction_job_id is not None
    finally:
        session.rollback()
        session.close()
        engine.dispose()


@pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
def test_collect_once_claims_only_the_source_monitor_job() -> None:
    engine = create_db_engine(DATABASE_URL)
    session = Session(engine)
    try:
        brand = _seed(session)
        registered = register_source(
            session,
            url=URL_A,
            channel_type="official_homepage",
            brand_id=str(brand.id),
        )
        review_source(
            session,
            source_id=registered.source_id,
            verified=True,
            collection_permission="ALLOWED",
            purposes=("COLLECTION", "STORAGE"),
            evidence_ref="claim-test",
        )
        unrelated = JobQueue(session).enqueue(
            job_type="unrelated.synthetic",
            idempotency_key="unrelated-job-" + uuid4().hex,
            payload={"marker": "must remain pending"},
        )
        fetcher = SyntheticContentSource(
            [
                FetchedContent(
                    url=URL_A,
                    content_type="text/html",
                    body="<main><h1>Synthetic Claim</h1></main>",
                )
            ]
        )
        result = collect_once(
            session,
            source_id=registered.source_id,
            worker_id="claim-worker",
            execution_key="claim-round",
            fetcher=fetcher,
        )
        assert result.job_id != str(unrelated.id)
        assert result.status == "SUCCESS"
        assert result.version_id is not None
        assert result.extraction_job_id is not None
        assert session.get(models.CollectionJob, unrelated.id).status == "PENDING"
    finally:
        session.rollback()
        session.close()
        engine.dispose()


@pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
def test_purpose_permissions_are_independent_and_explicit() -> None:
    engine = create_db_engine(DATABASE_URL)
    session = Session(engine)
    try:
        brand = _seed(session)
        registered = register_source(
            session,
            url=URL_A,
            channel_type="official_homepage",
            brand_id=str(brand.id),
            evidence_ref="purpose-test",
        )
        reviewed = review_source(
            session,
            source_id=registered.source_id,
            verified=True,
            collection_permission="ALLOWED",
            purpose_decisions={
                PolicyPurpose.COLLECTION: True,
                PolicyPurpose.STORAGE: True,
                PolicyPurpose.EXTERNAL_AI_TRANSFER: False,
            },
            evidence_ref="purpose-review",
        )
        assert [(d.purpose, d.allowed) for d in reviewed.purpose_decisions] == [
            ("COLLECTION", True),
            ("EXTERNAL_AI_TRANSFER", False),
            ("STORAGE", True),
        ]

        allowed = resolve_source_purposes(session, registered.source_id)
        assert allowed[PolicyPurpose.COLLECTION]
        assert allowed[PolicyPurpose.STORAGE]
        assert not allowed[PolicyPurpose.PROCESSING]
        assert not allowed[PolicyPurpose.INTERNAL_ANALYSIS]
        assert not allowed[PolicyPurpose.SERVICE_DISPLAY]
        assert not allowed[PolicyPurpose.EXTERNAL_AI_TRANSFER]
        assert inspect_source(session, source_id=registered.source_id).missing == ()

        reviewed = review_source(
            session,
            source_id=registered.source_id,
            verified=True,
            collection_permission="ALLOWED",
            purpose_decisions={
                PolicyPurpose.STORAGE: False,
                PolicyPurpose.PROCESSING: True,
            },
            evidence_ref="purpose-revocation",
        )
        assert [(d.purpose, d.allowed) for d in reviewed.purpose_decisions] == [
            ("PROCESSING", True),
            ("STORAGE", False),
        ]
        allowed = resolve_source_purposes(session, registered.source_id)
        assert not allowed[PolicyPurpose.STORAGE]
        assert allowed[PolicyPurpose.PROCESSING]
        assert allowed[PolicyPurpose.COLLECTION]
        assert inspect_source(session, source_id=registered.source_id).missing == (
            "storage_purpose_missing",
        )
    finally:
        session.rollback()
        session.close()
        engine.dispose()


@pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
def test_missing_explicit_purposes_do_not_change_existing_state() -> None:
    engine = create_db_engine(DATABASE_URL)
    session = Session(engine)
    try:
        brand = _seed(session)
        registered = register_source(
            session,
            url=URL_A,
            channel_type="official_homepage",
            brand_id=str(brand.id),
        )
        reviewed = review_source(
            session,
            source_id=registered.source_id,
            verified=True,
            collection_permission="ALLOWED",
            evidence_ref="no-purpose-decisions",
        )
        assert reviewed.purpose_decisions == ()
        decisions = resolve_source_purposes(session, registered.source_id)
        assert not any(decisions.values()), decisions
        assert inspect_source(session, source_id=registered.source_id).missing == (
            "collection_purpose_missing",
            "storage_purpose_missing",
        )
    finally:
        session.rollback()
        session.close()
        engine.dispose()


@pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
def test_collection_is_blocked_when_the_storage_purpose_is_missing() -> None:
    engine = create_db_engine(DATABASE_URL)
    session = Session(engine)
    try:
        brand = _seed(session)
        registered = register_source(
            session,
            url=URL_A,
            channel_type="official_homepage",
            brand_id=str(brand.id),
        )
        review_source(
            session,
            source_id=registered.source_id,
            verified=True,
            collection_permission="ALLOWED",
            purposes=("COLLECTION",),
            evidence_ref="storage-purpose-block",
        )
        fetcher = SyntheticContentSource(
            [
                FetchedContent(
                    url=URL_A,
                    content_type="text/html",
                    body="<main><h1>Not Collected</h1></main>",
                )
            ]
        )
        with pytest.raises(PocError, match="source is not ready"):
            collect_once(
                session,
                source_id=registered.source_id,
                worker_id="blocked-worker",
                fetcher=fetcher,
            )
        assert _source_version_count(session, registered.source_id) == 0
        jobs = session.scalar(select(func.count()).select_from(models.CollectionJob))
        assert jobs == 0
    finally:
        session.rollback()
        session.close()
        engine.dispose()


@pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
def test_failed_refetch_preserves_the_existing_content_version() -> None:
    retry_url = "https://example.invalid/synthetic-retry"
    engine = create_db_engine(DATABASE_URL)
    session = Session(engine)
    try:
        brand = _seed(session)
        registered = register_source(
            session,
            url=retry_url,
            channel_type="official_homepage",
            brand_id=str(brand.id),
        )
        review_source(
            session,
            source_id=registered.source_id,
            verified=True,
            collection_permission="ALLOWED",
            purposes=("COLLECTION", "STORAGE"),
            evidence_ref="retry-test",
        )
        body = "<main><h1>Synthetic Latte</h1><p>First, single cup</p></main>"
        first = collect_once(
            session,
            source_id=registered.source_id,
            worker_id="retry-worker",
            request_budget=1,
            fetcher=SyntheticContentSource(
                [FetchedContent(url=retry_url, content_type="text/html", body=body)]
            ),
        )
        assert first.status == "SUCCESS"
        assert first.version_id is not None
        stable_hash = _latest_version(session, registered.source_id).content_hash

        failed = collect_once(
            session,
            source_id=registered.source_id,
            worker_id="retry-worker",
            execution_key="retry-round",
            request_budget=1,
            fetcher=_FailingSyntheticSource(),
        )
        assert failed.status == "FAILED"
        assert failed.issues == ("transport.unavailable",)
        assert failed.version_id is None
        assert failed.extraction_job_id is None
        assert _source_version_count(session, registered.source_id) == 1
        assert (
            _latest_version(session, registered.source_id).content_hash == stable_hash
        )
        block = session.scalar(
            select(models.ContentBlock.block_text).where(
                models.ContentBlock.content_version_id
                == _latest_version(session, registered.source_id).id
            )
        )
        assert block == body
        job = session.get(models.CollectionJob, UUID(failed.job_id))
        assert job is not None
        assert job.status == "FAILED"
        assert job.last_error_code == "transport.unavailable"
    finally:
        session.rollback()
        session.close()
        engine.dispose()


@pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
def test_unsupported_response_format_creates_no_version() -> None:
    media_url = "https://example.invalid/synthetic-pdf"
    engine = create_db_engine(DATABASE_URL)
    session = Session(engine)
    try:
        brand = _seed(session)
        registered = register_source(
            session,
            url=media_url,
            channel_type="official_homepage",
            brand_id=str(brand.id),
        )
        review_source(
            session,
            source_id=registered.source_id,
            verified=True,
            collection_permission="ALLOWED",
            purposes=("COLLECTION", "STORAGE"),
            evidence_ref="format-test",
        )
        result = collect_once(
            session,
            source_id=registered.source_id,
            worker_id="format-worker",
            request_budget=1,
            fetcher=SyntheticContentSource(
                [
                    FetchedContent(
                        url=media_url,
                        content_type="application/pdf",
                        body="%PDF-1.4 synthetic payload",
                    )
                ]
            ),
        )
        assert result.status == "FAILED"
        assert result.issues == ("monitor.content_type",)
        assert result.version_id is None
        assert result.extraction_job_id is None
        assert _source_version_count(session, registered.source_id) == 0
        job = session.get(models.CollectionJob, UUID(result.job_id))
        assert job is not None
        assert job.status == "FAILED"
        assert job.last_error_code == "collection.monitor_failed"
    finally:
        session.rollback()
        session.close()
        engine.dispose()


@pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
def test_duplicate_collection_reuses_existing_version() -> None:
    url = "https://example.invalid/synthetic-duplicate"
    engine = create_db_engine(DATABASE_URL)
    session = Session(engine)
    try:
        brand = _seed(session)
        registered = register_source(
            session,
            url=url,
            channel_type="official_homepage",
            brand_id=str(brand.id),
        )
        review_source(
            session,
            source_id=registered.source_id,
            verified=True,
            collection_permission="ALLOWED",
            purposes=("COLLECTION", "STORAGE"),
            evidence_ref="duplicate-collection",
        )
        body = "<main><h1>Synthetic Latte</h1><p>Same page in two rounds</p></main>"
        def new_fetcher() -> SyntheticContentSource:
            return SyntheticContentSource(
                [FetchedContent(url=url, content_type="text/html", body=body)]
            )

        first = collect_once(
            session,
            source_id=registered.source_id,
            worker_id="duplicate-worker",
            execution_key="duplicate-round-1",
            request_budget=1,
            fetcher=new_fetcher(),
        )
        assert first.status == "SUCCESS"
        assert first.version_id is not None
        assert _source_version_count(session, registered.source_id) == 1
        version = _latest_version(session, registered.source_id)
        assert version is not None
        assert version.version_number == 1
        stable_hash = version.content_hash

        second = collect_once(
            session,
            source_id=registered.source_id,
            worker_id="duplicate-worker",
            execution_key="duplicate-round-2",
            request_budget=1,
            fetcher=new_fetcher(),
        )
        assert second.status == "UNCHANGED"
        assert second.version_id is None
        assert second.extraction_job_id is None

        assert _source_version_count(session, registered.source_id) == 1
        version_again = _latest_version(session, registered.source_id)
        assert version_again is not None
        assert version_again.id == version.id
        assert version_again.content_hash == stable_hash
        block = session.scalar(
            select(models.ContentBlock.block_text).where(
                models.ContentBlock.content_version_id == version.id
            )
        )
        assert block == body

        extraction_jobs = list(
            session.scalars(
                select(models.CollectionJob).where(
                    models.CollectionJob.job_type == "promotion.extract"
                )
            )
        )
        assert len(extraction_jobs) == 1
        assert extraction_jobs[0].idempotency_key == f"extraction:{version.id}"
        second_job = session.get(models.CollectionJob, UUID(second.job_id))
        assert second_job is not None
        assert second_job.status == "SUCCEEDED"
        assert second_job.last_error_code is None
    finally:
        session.rollback()
        session.close()
        engine.dispose()

"""Integration tests for local official-source POC and distinct purpose grants."""

from __future__ import annotations

import os
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.contracts.enums import PolicyPurpose
from app.db import models
from app.db.engine import create_db_engine
from app.discovery import FetchedContent, SyntheticContentSource
from app.discovery.source_poc import (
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

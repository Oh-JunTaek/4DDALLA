"""DB-backed tests for the one-step extraction job adapter."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.contracts.enums import (
    CollectionPermissionStatus,
    ContentClassification,
    ExecutionStatus,
    PolicyPurpose,
    SourceIdentityStatus,
)
from app.db import models
from app.db.engine import create_db_engine
from app.promotion import (
    ContentAccessGrant,
    ContentBlock,
    ContentBlockKind,
    ContentEvidence,
    content_digest,
)
from app.promotion.contracts import (
    BenefitKind,
    EvidenceAnchor,
    ExtractedItem,
    PromotionCandidateDraft,
)
from app.promotion.extraction import (
    ExtractionModelResponse,
    PromotionExtractor,
    ScriptedExtractionModel,
)
from app.promotion.extraction_worker import process_extraction_job
from app.promotion.queue import JobQueue
from app.promotion.repository import PostgresContentRepository
from app.promotion.validation import PromotionValidator

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()


def _seed(
    session: Session, *, processing_allowed: bool = True
) -> tuple[models.Source, models.ContentVersion]:
    brand = models.Brand(canonical_name="Extraction Worker Brand " + uuid4().hex)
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
        models.SourceAccessGrant(
            source_id=source.id,
            purpose=PolicyPurpose.PROCESSING.value,
            allowed=processing_allowed,
            decided_at=datetime.now(UTC),
            evidence_ref="synthetic-evaluation-allowed" if processing_allowed else None,
        )
    )
    session.flush()
    body = "<main><h1>Latte</h1><p>5,000 -> 4,000</p></main>"
    evidence = ContentEvidence(
        content_id=uuid4(),
        version_number=1,
        source_id=source.id,
        url=source.canonical_url,
        content_hash="pending",
        observed_at=datetime.now(UTC),
        blocks=(ContentBlock(block_id="main", kind=ContentBlockKind.HTML, text=body),),
        access=ContentAccessGrant(
            identity_status=SourceIdentityStatus.VERIFIED,
            collection_permission=CollectionPermissionStatus.ALLOWED,
            permitted_purposes=(PolicyPurpose.PROCESSING,),
        ),
    )
    evidence.content_hash = content_digest(evidence)
    version = PostgresContentRepository(session).save_version(
        source_id=source.id,
        url=source.canonical_url,
        content_hash=evidence.content_hash,
        blocks=evidence.blocks,
        observed_at=evidence.observed_at,
        external_content_id="synthetic-extraction",
        version_number=1,
    )
    session.add(
        models.ContentAccessEvent(
            content_version_id=version.id,
            purpose=PolicyPurpose.PROCESSING.value,
            identity_status=SourceIdentityStatus.VERIFIED.value,
            collection_permission=CollectionPermissionStatus.ALLOWED.value,
            granted_at=evidence.observed_at,
        )
    )
    session.flush()
    return source, version


@pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
def test_extraction_job_records_evidence_and_validation_revision() -> None:
    engine = create_db_engine(DATABASE_URL)
    session = Session(engine)
    try:
        _source, version = _seed(session)
        model = ScriptedExtractionModel(
            [
                ExtractionModelResponse(
                    classification=ContentClassification.PROMOTION,
                    candidates=(
                        PromotionCandidateDraft(
                            title="Latte",
                            items=(
                                ExtractedItem(
                                    name="Latte",
                                    benefit_kind=BenefitKind.DISCOUNT,
                                    list_price_krw=5000,
                                    sale_price_krw=4000,
                                ),
                            ),
                            evidence=(
                                EvidenceAnchor(target="main", quote="5,000 -> 4,000"),
                            ),
                        ),
                    ),
                )
            ]
        )
        extractor = PromotionExtractor(PostgresContentRepository(session), model)
        dequeued = JobQueue(session)
        job = dequeued.enqueue(
            job_type="promotion.extract",
            idempotency_key=f"extraction:{version.id}",
            payload={
                "content_version_id": str(version.id),
                "source_id": str(version.id),
                "source_content_external_id": None,
            },
        )
        # The payload above deliberately lacks source_context; the worker only
        # needs the immutable content version boundary.
        claim = dequeued.claim("extractor-1")
        assert claim is not None and claim.id == job.id
        result = process_extraction_job(
            session,
            job.id,
            "extractor-1",
            extractor=extractor,
            validator=PromotionValidator(),
        )
        assert result is not None
        assert result.execution_status is ExecutionStatus.SUCCESS
        session.expire_all()
        stored_job = session.get(models.CollectionJob, job.id)
        assert stored_job is not None and stored_job.status == "SUCCEEDED"
        assert (
            session.scalar(select(func.count()).select_from(models.ExtractionRun)) == 1
        )
        assert (
            session.scalar(select(func.count()).select_from(models.PromotionRevision))
            == 1
        )
        assert (
            session.scalar(select(func.count()).select_from(models.PublicationRecord))
            == 0
        )
    finally:
        session.rollback()
        session.close()
        engine.dispose()


@pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
def test_revoked_processing_permission_prevents_result_storage() -> None:
    engine = create_db_engine(DATABASE_URL)
    session = Session(engine)
    try:
        _source, version = _seed(session, processing_allowed=False)
        model = ScriptedExtractionModel(
            [
                ExtractionModelResponse(
                    classification=ContentClassification.PROMOTION,
                    candidates=(
                        PromotionCandidateDraft(
                            title="Latte",
                            items=(
                                ExtractedItem(
                                    benefit_kind=BenefitKind.DISCOUNT,
                                    list_price_krw=5000,
                                    sale_price_krw=4000,
                                ),
                            ),
                            evidence=(
                                EvidenceAnchor(target="main", quote="5,000 -> 4,000"),
                            ),
                        ),
                    ),
                )
            ]
        )
        extractor = PromotionExtractor(PostgresContentRepository(session), model)
        job = JobQueue(session).enqueue(
            job_type="promotion.extract",
            idempotency_key=f"extraction:{version.id}",
            payload={
                "content_version_id": str(version.id),
                "source_id": str(version.source_content_id),
            },
        )
        JobQueue(session).claim("extractor-1")
        result = process_extraction_job(
            session, job.id, "extractor-1", extractor=extractor
        )
        assert result is None
        session.expire_all()
        stored_job = session.get(models.CollectionJob, job.id)
        assert stored_job is not None and stored_job.status == "FAILED"
        assert (
            session.scalar(select(func.count()).select_from(models.ExtractionRun)) == 0
        )
        assert (
            session.scalar(select(func.count()).select_from(models.PromotionRevision))
            == 0
        )
    finally:
        session.rollback()
        session.close()
        engine.dispose()

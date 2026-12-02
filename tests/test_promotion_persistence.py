"""Live PostgreSQL integration test for the whole discount publication path."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.contracts.enums import (
    CollectionPermissionStatus,
    ContentClassification,
    PolicyPurpose,
    PromotionScopeType,
    ScopeCompleteness,
    SourceIdentityStatus,
)
from app.db import models
from app.db.engine import create_db_engine
from app.promotion import (
    ContentAccessGrant,
    ContentBlock,
    ContentBlockKind,
    ContentEvidence,
    PromotionExtractor,
    PromotionValidator,
    ScriptedExtractionModel,
    content_digest,
)
from app.promotion.contracts import (
    BenefitKind,
    EvidenceAnchor,
    ExtractedItem,
    PromotionCandidateDraft,
    PromotionValidationStatus,
)
from app.promotion.extraction import ExtractionModelResponse
from app.promotion.matching import StoreIdentityEvidence, StorePromotionMatcher
from app.promotion.publication import (
    PublicationContext,
    PublicationPermission,
    PublicationService,
    StoreOperationalState,
)
from app.promotion.queue import JobQueue
from app.promotion.repository import (
    PostgresContentRepository,
    PromotionPersistence,
    find_published_projection,
)

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()


@pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
def test_synthetic_content_candidate_publication_path_and_queue() -> None:
    engine = create_db_engine(DATABASE_URL)
    session = Session(engine)
    now = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
    try:
        source = models.Source(
            channel_type="official_homepage",
            canonical_url="https://example.invalid/synthetic-offer",
            collection_permission=CollectionPermissionStatus.ALLOWED.value,
            permitted_method="HTML",
        )
        session.add(source)
        session.flush()
        body = "<main><h1>Latte</h1><p>5,000 → 4,000</p><p>2026-12-01 ~ 2026-12-31</p></main>"
        evidence = ContentEvidence(
            content_id=uuid4(),
            version_number=1,
            source_id=source.id,
            url=source.canonical_url,
            content_hash="pending",
            observed_at=now,
            blocks=(
                ContentBlock(block_id="main", kind=ContentBlockKind.HTML, text=body),
            ),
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
            observed_at=now,
            external_content_id="synthetic-offer-1",
            version_number=1,
        )
        session.add(
            models.ContentAccessEvent(
                content_version_id=version.id,
                purpose=PolicyPurpose.PROCESSING.value,
                identity_status=SourceIdentityStatus.VERIFIED.value,
                collection_permission=CollectionPermissionStatus.ALLOWED.value,
                granted_at=now,
            )
        )
        session.flush()

        stored_evidence = PostgresContentRepository(session).get(version.id)
        assert stored_evidence is not None
        assert stored_evidence.content_hash == evidence.content_hash

        model = ScriptedExtractionModel(
            [
                ExtractionModelResponse(
                    classification=ContentClassification.PROMOTION,
                    candidates=(
                        PromotionCandidateDraft(
                            title="Latte offer",
                            items=(
                                ExtractedItem(
                                    name="Latte",
                                    benefit_kind=BenefitKind.DISCOUNT,
                                    list_price_krw=5000,
                                    sale_price_krw=4000,
                                ),
                            ),
                            start_at=datetime(2026, 12, 1, tzinfo=UTC),
                            end_at=datetime(2026, 12, 31, tzinfo=UTC),
                            scope_type=PromotionScopeType.ALL_STORES,
                            scope_complete=ScopeCompleteness.COMPLETE,
                            evidence=(
                                EvidenceAnchor(target="main", quote="Latte 5,000"),
                            ),
                        ),
                    ),
                )
            ]
        )
        extracted = PromotionExtractor(
            PostgresContentRepository(session), model
        ).execute(stored_evidence.content_id)
        assert extracted.execution_status.value == "SUCCESS"
        candidate = extracted.candidates[0]
        candidate.brand_id = uuid4()
        persistence = PromotionPersistence(session)
        stored_extraction = persistence.record_extraction(
            extracted, content_version_id=version.id
        )
        assert stored_extraction.run.id == stored_extraction.candidates[0].run_id
        assert (
            persistence.record_extraction(
                extracted, content_version_id=version.id
            ).run.id
            == stored_extraction.run.id
        )

        validation = PromotionValidator().validate(candidate, stored_evidence)
        assert validation.status is PromotionValidationStatus.VALIDATED
        promotion, revision = persistence.create_promotion_revision(
            candidate, validation, content_version_id=version.id
        )
        store = models.Store()
        session.add(store)
        session.flush()
        store_id = store.id
        match = StorePromotionMatcher().match(
            candidate,
            validation,
            StoreIdentityEvidence(
                store_id=store_id,
                display_name="Synthetic Store",
                brand_id=candidate.brand_id,
                identity_verified=True,
            ),
        )
        assert match.status.value == "CONFIRMED"
        published = PublicationService().evaluate(
            candidate,
            validation,
            match,
            PublicationContext(
                store_id=store_id,
                store_name="Synthetic Store",
                latitude=37.3852,
                longitude=127.1233,
                operational_state=StoreOperationalState.OPEN,
                display_permission=PublicationPermission.GRANTED,
                source_url=source.canonical_url,
            ),
            now=datetime(2026, 12, 5, tzinfo=UTC),
        )
        assert published.bucket.value == "CONFIRMED_LIST"
        record = persistence.record_publication(
            candidate,
            validation,
            match,
            published,
            promotion=promotion,
            revision=revision,
            store_id=store_id,
            now=datetime(2026, 12, 5, tzinfo=UTC),
        )
        assert record is not None

        readable = find_published_projection(
            session,
            store_id=store_id,
            center_latitude=37.3852,
            center_longitude=127.1233,
            radius_m=800,
        )
        assert len(readable) == 1
        assert readable[0]["promotion_id"] == str(candidate.candidate_id)
        from app.promotions_api import list_promotions

        api = list_promotions(
            center_latitude=37.3852,
            center_longitude=127.1233,
            radius_m=800,
            category=None,
            limit=50,
            db=session,
        )
        assert api["count"] == 1
        assert api["stores"][0]["store_id"] == str(store_id)
        assert api["stores"][0]["promotions"][0]["title"] == "Latte offer"

        queue = JobQueue(session)
        job = queue.enqueue(
            job_type="synthetic.extraction",
            idempotency_key="synthetic-job-1",
            payload={"job_id": str(uuid4())},
        )
        claimed = queue.claim("worker-a")
        assert claimed is not None and claimed.id == job.id
        queue.succeed(job.id, "worker-a")
        assert session.get(models.CollectionJob, job.id).status == "SUCCEEDED"
        assert queue.claim("worker-b") is None

        withdrawn = PublicationService().evaluate(
            candidate,
            validation,
            match,
            PublicationContext(
                store_id=store_id,
                store_name="Synthetic Store",
                latitude=37.3852,
                longitude=127.1233,
                operational_state=StoreOperationalState.OPEN,
                display_permission=PublicationPermission.REVOKED,
                source_url=source.canonical_url,
            ),
            now=datetime(2026, 12, 5, tzinfo=UTC),
        )
        assert withdrawn.bucket.value == "HIDDEN"
        assert persistence.record_publication(
            candidate,
            validation,
            match,
            withdrawn,
            promotion=promotion,
            revision=revision,
            store_id=store_id,
            now=datetime(2026, 12, 5, tzinfo=UTC),
        )
        assert find_published_projection(session, store_id=store_id) == []
    finally:
        session.rollback()
        session.close()
        engine.dispose()

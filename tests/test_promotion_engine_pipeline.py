"""End-to-end, DB-free test for the final engine chain."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from app.contracts.enums import (
    CollectionPermissionStatus,
    ContentClassification,
    PolicyPurpose,
    PromotionScopeType,
    ScopeCompleteness,
    SourceIdentityStatus,
    StoreApplicabilityStatus,
)
from app.promotion import (
    ContentAccessGrant,
    ContentBlock,
    ContentBlockKind,
    ContentEvidence,
    InMemoryContentRepository,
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


def _content(verified: bool = True) -> ContentEvidence:
    evidence = ContentEvidence(
        content_id=uuid4(),
        version_number=1,
        source_id=uuid4(),
        url="https://example.com/synthetic-offer",
        content_hash="pending",
        observed_at=datetime(2026, 12, 1, tzinfo=UTC),
        blocks=(
            ContentBlock(
                block_id="main",
                kind=ContentBlockKind.HTML,
                text="<main><h1>Latte</h1><p>5,000 → 4,000</p></main>",
            ),
        ),
        access=ContentAccessGrant(
            identity_status=(
                SourceIdentityStatus.VERIFIED
                if verified
                else SourceIdentityStatus.REVIEW_REQUIRED
            ),
            collection_permission=CollectionPermissionStatus.ALLOWED,
            permitted_purposes=(PolicyPurpose.PROCESSING,),
        ),
    )
    evidence.content_hash = content_digest(evidence)
    return evidence


def _response() -> ExtractionModelResponse:
    return ExtractionModelResponse(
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
                evidence=(EvidenceAnchor(target="main", quote="Latte 5,000"),),
            ),
        ),
    )


def test_extraction_validator_matcher_and_publication_chain() -> None:
    evidence = _content()
    extractor = PromotionExtractor(
        InMemoryContentRepository([evidence]),
        ScriptedExtractionModel((_response(),)),
    )
    extracted = extractor.execute(evidence.content_id)
    assert extracted.execution_status.value == "SUCCESS"
    assert len(extracted.candidates) == 1
    candidate = extracted.candidates[0]
    event_brand_id = uuid4()
    candidate.brand_id = event_brand_id

    validation = PromotionValidator().validate(
        candidate,
        evidence,
        validated_at=datetime(2026, 12, 2, tzinfo=UTC),
    )
    assert validation.status is PromotionValidationStatus.VALIDATED

    store = StoreIdentityEvidence(
        store_id=uuid4(),
        display_name="Synthetic Store",
        brand_id=event_brand_id,
        identity_verified=True,
        evidence_refs=("store-match-1",),
    )
    included = StorePromotionMatcher().match(candidate, validation, store)
    assert included.status is StoreApplicabilityStatus.CONFIRMED
    assert included.requires_review is False

    publication = PublicationService().evaluate(
        candidate,
        validation,
        included,
        PublicationContext(
            store_id=store.store_id,
            store_name="Synthetic Store",
            operational_state=StoreOperationalState.OPEN,
            display_permission=PublicationPermission.GRANTED,
            source_url="https://example.com/synthetic-offer",
        ),
        now=datetime(2026, 12, 5, tzinfo=UTC),
    )
    assert publication.bucket.value == "CONFIRMED_LIST"
    assert publication.projection is not None
    assert publication.projection.list_price_krw == 5000
    assert publication.projection.sale_price_krw == 4000


def test_candidate_bound_to_one_version_cannot_be_validated_against_another() -> None:
    evidence = _content()
    extracted = PromotionExtractor(
        InMemoryContentRepository([evidence]),
        ScriptedExtractionModel((_response(),)),
    ).execute(evidence.content_id)
    assert extracted.execution_status.value == "SUCCESS"

    other = _content()
    validation = PromotionValidator().validate(
        extracted.candidates[0],
        other,
        validated_at=datetime(2026, 12, 2, tzinfo=UTC),
    )
    assert validation.status is PromotionValidationStatus.REVIEW_REQUIRED
    assert "candidate.content_id_mismatch" in {
        check.code for check in validation.checks
    }

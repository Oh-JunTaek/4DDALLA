"""DB-free tests for the PromotionExtractor (LONG-RUN-05 PART B).

The tests treat the structured model as a scripted boundary. They do not
"prove" a model's natural-language accuracy; they pin the engine's orchestration
guarantees: no consent, no call; no bind, no model; OCR failure is not content
rejection; identical text is not duplicated.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.contracts.enums import (
    CollectionPermissionStatus,
    ContentClassification,
    ExecutionStatus,
    PolicyPurpose,
    PromotionScopeType,
    SourceIdentityStatus,
)
from app.promotion import (
    ContentAccessGrant,
    ContentBlock,
    ContentBlockKind,
    ContentEvidence,
    ContentImage,
    InMemoryContentRepository,
    PromotionExtractor,
    ScriptedExtractionModel,
    ScriptedOcrProvider,
    content_digest,
)
from app.promotion.contracts import (
    BenefitKind,
    EvidenceAnchor,
    ExtractedItem,
    PromotionCandidateDraft,
    extraction_idempotency_key,
)
from app.promotion.extraction import (
    ExtractionModelResponse,
    OcrFragment,
    OcrResult,
    ProcessingExecutionMode,
)


def _content(
    *,
    body: str = "Latte 5,000 → 4,000",
    identity_status=SourceIdentityStatus.VERIFIED,
    permission=CollectionPermissionStatus.ALLOWED,
    purposes=(PolicyPurpose.PROCESSING,),
    with_image: bool = False,
    version: int = 1,
) -> ContentEvidence:
    evidence = ContentEvidence(
        content_id=uuid4(),
        version_number=version,
        source_id=uuid4(),
        url="https://example.com/offer",
        content_hash="pending",
        observed_at=datetime(2026, 10, 1, tzinfo=UTC),
        blocks=(
            ContentBlock(
                block_id="headline",
                kind=ContentBlockKind.TEXT,
                text=body,
            ),
        ),
        images=(
            (
                ContentImage(
                    image_id="menu-image",
                    sha256=hashlib.sha256(b"image").hexdigest(),
                    content_type="image/png",
                ),
            )
            if with_image
            else ()
        ),
        access=ContentAccessGrant(
            identity_status=identity_status,
            collection_permission=permission,
            permitted_purposes=purposes,
        ),
    )
    evidence.content_hash = content_digest(evidence)
    return evidence


def _candidate(**overrides) -> PromotionCandidateDraft:
    data = {
        "title": "Latte offer",
        "items": (
            ExtractedItem(
                name="Latte",
                benefit_kind=BenefitKind.DISCOUNT,
                list_price_krw=5000,
                sale_price_krw=4000,
            ),
        ),
        "start_at": datetime(2026, 10, 1, tzinfo=UTC),
        "end_at": datetime(2026, 10, 31, tzinfo=UTC),
        "scope_type": PromotionScopeType.ALL_STORES,
        "evidence": (EvidenceAnchor(target="headline", quote="Latte 5,000"),),
    }
    data.update(overrides)
    return PromotionCandidateDraft(**data)


def _run(
    content: ContentEvidence,
    drafts,
    *,
    model=None,
    extractor=None,
    repository=None,
) -> tuple[object, object]:
    model = model or ScriptedExtractionModel(
        [
            ExtractionModelResponse(
                candidates=tuple(drafts), classification=ContentClassification.PROMOTION
            )
        ]
    )
    repo = repository or InMemoryContentRepository([content])
    extractor = extractor or PromotionExtractor(repo, model)
    return extractor.execute(content.content_id), model


def test_untrusted_identity_or_permission_is_restricted_without_a_model_call() -> None:
    content = _content(identity_status=SourceIdentityStatus.REVIEW_REQUIRED)
    model = ScriptedExtractionModel([])
    result = PromotionExtractor(InMemoryContentRepository([content]), model).execute(
        content.content_id
    )
    assert result.execution_status.value == "RESTRICTED"
    assert result.candidates == ()
    assert model.requests == []


@pytest.mark.parametrize(
    ("identity_status", "permission", "purposes", "code"),
    [
        (
            SourceIdentityStatus.REVIEW_REQUIRED,
            CollectionPermissionStatus.ALLOWED,
            (PolicyPurpose.PROCESSING,),
            "extraction.source_identity_unverified",
        ),
        (
            SourceIdentityStatus.VERIFIED,
            CollectionPermissionStatus.UNKNOWN,
            (PolicyPurpose.PROCESSING,),
            "extraction.collection_permission",
        ),
        (
            SourceIdentityStatus.VERIFIED,
            CollectionPermissionStatus.ALLOWED,
            (),
            "extraction.processing_permission",
        ),
    ],
)
def test_extraction_gate_prevents_model_invocation(
    identity_status, permission, purposes, code
) -> None:
    content = _content(
        identity_status=identity_status,
        permission=permission,
        purposes=purposes,
    )
    model = ScriptedExtractionModel(
        [ExtractionModelResponse(candidates=(_candidate(),))]
    )
    result = PromotionExtractor(InMemoryContentRepository([content]), model).execute(
        content.content_id
    )
    assert result.execution_status.value == "RESTRICTED"
    assert [issue.error_code for issue in result.issues] == [code]
    assert model.requests == []


def test_hash_mismatch_fails_before_extraction() -> None:
    content = _content()
    content_hash = content.content_hash
    content.content_hash = hashlib.sha256(b"tampered").hexdigest()
    try:
        model = ScriptedExtractionModel(
            [ExtractionModelResponse(candidates=(_candidate(),))]
        )
        result = PromotionExtractor(
            InMemoryContentRepository([content]), model
        ).execute(content.content_id)
        assert result.execution_status.value == "FAILED"
        assert {issue.error_code for issue in result.issues} == {
            "extraction.evidence_integrity"
        }
        assert model.requests == []
    finally:
        content.content_hash = content_hash


def test_missing_content_is_a_failure_not_a_silent_success() -> None:
    model = ScriptedExtractionModel([])
    result = PromotionExtractor(InMemoryContentRepository(), model).execute(uuid4())
    assert result.execution_status.value == "FAILED"
    assert [issue.error_code for issue in result.issues] == [
        "extraction.content_unavailable"
    ]
    assert result.candidates == ()


def test_empty_candidate_list_is_success_not_failure() -> None:
    content = _content()
    model = ScriptedExtractionModel(
        [ExtractionModelResponse(classification=ContentClassification.NON_PROMOTION)]
    )
    result = PromotionExtractor(InMemoryContentRepository([content]), model).execute(
        content.content_id
    )
    assert result.execution_status is ExecutionStatus.SUCCESS
    assert result.classification is ContentClassification.NON_PROMOTION
    assert result.candidates == ()
    assert [issue for issue in result.issues] == []


def test_extraction_uses_normalized_text_and_emits_traceable_candidates() -> None:
    content = _content(body="  Latte   5,000 → 4,000  ")
    draft = _candidate()
    result, model = _run(content, [draft])
    assert result.execution_status.value == "SUCCESS"
    assert result.content_hash == content.content_hash
    assert result.unresolved_fields == ()
    assert len(result.candidates) == 1
    candidate = result.candidates[0]
    assert candidate.title == "Latte offer"
    assert candidate.items[0].list_price_krw == 5000
    assert candidate.items[0].sale_price_krw == 4000
    assert candidate.version == 1
    assert candidate.candidate_id
    assert model.requests[0].segments[0].text == "Latte 5,000 → 4,000"
    assert model.requests[0].content_hash == content.content_hash


def test_exact_duplicate_proposals_are_collapsed() -> None:
    content = _content()
    draft = _candidate()
    result, model = _run(content, [draft, draft])
    assert len(result.candidates) == 1
    assert len(model.requests) == 1


def test_model_exhaustion_is_a_failure_not_a_silent_empty_result() -> None:
    content = _content()
    model = ScriptedExtractionModel([])
    result = PromotionExtractor(InMemoryContentRepository([content]), model).execute(
        content.content_id
    )
    assert result.execution_status.value == "FAILED"
    assert [issue.error_code for issue in result.issues] == [
        "synthetic_extraction_exhausted"
    ]
    assert result.candidates == ()


def test_ocr_is_optional_no_text_is_not_a_failed_extraction() -> None:
    content = _content(with_image=True)
    ocr = ScriptedOcrProvider(
        {
            "menu-image": OcrResult(
                image_id="menu-image",
                fragments=(
                    OcrFragment(
                        text="1+1",
                        confidence=0.93,
                        bbox=(12.0, 20.0, 40.0, 34.0),
                    ),
                ),
                model_id="synthetic-ocr",
                model_version="1.0",
            )
        }
    )
    model = ScriptedExtractionModel(
        [ExtractionModelResponse(classification=ContentClassification.NON_PROMOTION)]
    )
    extractor = PromotionExtractor(
        InMemoryContentRepository([content]),
        model,
        ocr_provider=ocr,
    )
    result = extractor.execute(content.content_id)
    assert result.execution_status.value == "SUCCESS"
    assert result.candidates == ()
    assert ocr.calls == ["menu-image"]
    assert model.requests[0].segments[-1].text == "1+1"
    assert model.requests[0].image_ids == ("menu-image",)


def test_ocr_failure_is_recorded_without_erasing_text_evidence() -> None:
    content = _content(with_image=True)
    ocr = ScriptedOcrProvider({})
    raw_model = ScriptedExtractionModel(
        [ExtractionModelResponse(classification=ContentClassification.NON_PROMOTION)]
    )
    result = PromotionExtractor(
        InMemoryContentRepository([content]),
        raw_model,
        ocr_provider=ocr,
    ).execute(content.content_id)
    assert result.execution_status.value == "SUCCESS"
    assert [issue.error_code for issue in result.issues] == [
        "extraction.ocr_unavailable"
    ]
    assert raw_model.requests[0].segments[0].text == content.blocks[0].text


def test_ocr_image_mismatch_is_rejected_instead_of_bound_to_another_image() -> None:
    content = _content(with_image=True)
    ocr = ScriptedOcrProvider(
        {
            "menu-image": OcrResult(
                image_id="another-image",
                fragments=(
                    OcrFragment(
                        text="1+1",
                        confidence=0.99,
                        bbox=(0.0, 0.0, 10.0, 10.0),
                    ),
                ),
            )
        }
    )
    extraction_model = ScriptedExtractionModel(
        [ExtractionModelResponse(classification=ContentClassification.NON_PROMOTION)]
    )
    result = PromotionExtractor(
        InMemoryContentRepository([content]),
        extraction_model,
        ocr_provider=ocr,
    ).execute(content.content_id)
    assert result.execution_status.value == "SUCCESS"
    assert "extraction.ocr_image_mismatch" in {
        issue.error_code for issue in result.issues
    }
    assert len(extraction_model.requests[0].segments) == 1
    assert "1+1" not in extraction_model.requests[0].segments[-1].text


def test_ocr_hash_mismatch_is_rejected() -> None:
    content = _content(with_image=True)
    ocr = ScriptedOcrProvider(
        {
            "menu-image": OcrResult(
                image_id="menu-image",
                image_hash="0" * 64,
                fragments=(
                    OcrFragment(
                        text="1+1",
                        confidence=0.99,
                        bbox=(0.0, 0.0, 10.0, 10.0),
                    ),
                ),
            )
        }
    )
    extraction_model = ScriptedExtractionModel(
        [ExtractionModelResponse(classification=ContentClassification.NON_PROMOTION)]
    )
    result = PromotionExtractor(
        InMemoryContentRepository([content]),
        extraction_model,
        ocr_provider=ocr,
    ).execute(content.content_id)
    assert result.execution_status.value == "SUCCESS"
    assert "extraction.ocr_hash_mismatch" in {
        issue.error_code for issue in result.issues
    }
    assert len(extraction_model.requests[0].segments) == 1


def test_low_confidence_ocr_is_surfaced_as_an_unresolved_field() -> None:
    content = _content(with_image=True)
    ocr = ScriptedOcrProvider(
        {
            "menu-image": OcrResult(
                image_id="menu-image",
                fragments=(
                    OcrFragment(
                        text="1+1", confidence=0.3, bbox=(0.0, 0.0, 10.0, 10.0)
                    ),
                ),
            )
        }
    )
    extraction_model = ScriptedExtractionModel(
        [ExtractionModelResponse(classification=ContentClassification.NON_PROMOTION)]
    )
    result = PromotionExtractor(
        InMemoryContentRepository([content]),
        extraction_model,
        ocr_provider=ocr,
    ).execute(content.content_id)
    assert result.execution_status.value == "SUCCESS"
    assert result.unresolved_fields == ("ocr.low_confidence",)
    assert "extraction.ocr_low_confidence" in {
        issue.error_code for issue in result.issues
    }
    assert extraction_model.requests[0].segments[-1].text == "1+1"


def test_empty_normalized_content_is_a_structured_failure_not_a_miss() -> None:
    content = _content()
    content.blocks = (
        ContentBlock(
            block_id="headline",
            kind=ContentBlockKind.HTML,
            text="<main><p></p></main>",
        ),
    )
    content.content_hash = content_digest(content)
    model = ScriptedExtractionModel(
        [ExtractionModelResponse(classification=ContentClassification.NON_PROMOTION)]
    )
    result = PromotionExtractor(
        InMemoryContentRepository([content]),
        model,
    ).execute(content.content_id)
    assert result.execution_status.value == "FAILED"
    assert [issue.error_code for issue in result.issues] == [
        "extraction.normalized_content_empty"
    ]
    assert model.requests == []


def test_invalid_model_response_is_a_structured_failure() -> None:
    content = _content()

    class InvalidResponseModel:
        provider_id = "synthetic-invalid"
        version = "1.0"

        def extract(self, request):
            return {"candidates": []}

    result = PromotionExtractor(
        InMemoryContentRepository([content]),
        InvalidResponseModel(),  # type: ignore[arg-type]
    ).execute(content.content_id)
    assert result.execution_status.value == "FAILED"
    assert "extraction.model_response_invalid" in {
        issue.error_code for issue in result.issues
    }


def test_external_processing_requires_a_separate_transfer_grant() -> None:
    content = _content()  # PROCESSING only
    model = ScriptedExtractionModel(
        [ExtractionModelResponse(candidates=(_candidate(),))]
    )
    extractor = PromotionExtractor(
        InMemoryContentRepository([content]),
        model,
        model_processing_mode=ProcessingExecutionMode.EXTERNAL,
    )
    result = extractor.execute(content.content_id)
    assert result.execution_status.value == "RESTRICTED"
    assert [issue.error_code for issue in result.issues] == [
        "extraction.external_ai_transfer_missing"
    ]
    assert model.requests == []


def test_idempotency_key_changes_only_for_version_bound_dimensions() -> None:
    kwargs = {
        "content_id": uuid4(),
        "content_hash": "a" * 64,
        "content_version": 1,
        "schema_version": "1.0",
        "extractor_version": "1.0.0",
        "model_id": "model-a",
        "model_version": "v1",
    }
    baseline = extraction_idempotency_key(**kwargs)
    repeated = extraction_idempotency_key(**kwargs)
    assert baseline == repeated
    changed_model = extraction_idempotency_key(**{**kwargs, "model_version": "v2"})
    assert changed_model != baseline
    changed_schema = extraction_idempotency_key(**{**kwargs, "schema_version": "1.1"})
    assert changed_schema != baseline


def test_model_identity_is_not_mistaken_for_candidate_identity() -> None:
    content = _content()
    model = ScriptedExtractionModel(
        [ExtractionModelResponse(candidates=(_candidate(),))],
        provider_id="synthetic-model",
    )
    result = PromotionExtractor(InMemoryContentRepository([content]), model).execute(
        content.content_id
    )
    assert result.model_id == "synthetic-model"
    assert result.candidates[0].candidate_id != content.content_id

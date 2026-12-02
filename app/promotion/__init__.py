"""Promotion processing package (LONG-RUN-05).

The package is split into four contractual layers that should travel
together but remain independently replaceable:

``content``      durable, injectable evidence envelope
``contracts``    shared schema for extraction and validation
``extraction``   model/orchestration boundary (no external calls)
``validation``   deterministic checks and review/rejection decisions
"""

from .content import (
    ContentAccessGrant,
    ContentBlock,
    ContentBlockKind,
    ContentEvidence,
    ContentImage,
    ContentIntegrityError,
    ContentRepository,
    InMemoryContentRepository,
    content_digest,
    evidence_text,
    verify_content_integrity,
)
from .contracts import (
    BenefitKind,
    CheckOutcome,
    ExtractedItem,
    PromotionCandidate,
    PromotionCandidateDraft,
    PromotionExtractionResult,
    PromotionValidationResult,
)
from .extraction import (
    ExtractionModelRequest,
    ExtractionModelResponse,
    MarkupTextExtractor,
    OcrFragment,
    OcrProvider,
    OcrResult,
    PromotionExtractor,
    ScriptedExtractionModel,
    ScriptedOcrProvider,
    TextExtractor,
)
from .validation import PromotionValidator, discount_measure

__all__ = [
    "BenefitKind",
    "CheckOutcome",
    "ContentAccessGrant",
    "ContentBlock",
    "ContentBlockKind",
    "ContentEvidence",
    "ContentImage",
    "ContentIntegrityError",
    "ContentRepository",
    "ExtractedItem",
    "ExtractionModelRequest",
    "ExtractionModelResponse",
    "InMemoryContentRepository",
    "MarkupTextExtractor",
    "OcrFragment",
    "OcrProvider",
    "OcrResult",
    "PromotionCandidate",
    "PromotionCandidateDraft",
    "PromotionExtractionResult",
    "PromotionExtractor",
    "PromotionValidationResult",
    "PromotionValidator",
    "ScriptedExtractionModel",
    "ScriptedOcrProvider",
    "TextExtractor",
    "content_digest",
    "discount_measure",
    "evidence_text",
    "verify_content_integrity",
]

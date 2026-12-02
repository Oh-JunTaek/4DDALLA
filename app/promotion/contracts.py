"""Promotion contracts (ENGINE_SPEC.md §6–§7 interfaces).

This module defines the durable input/output boundary used by the extraction
and validation engines.  It intentionally depends on the shared engine
envelope (``ContractModel``/``ExecutionIssue``/``ErrorSeverity``) and on the
common enums in ``app.contracts.enums``; no physical schema is assumed here.

Design constraints:

- Extraction and validation are separate approval layers.  A candidate is
  never a published promotion; ``VALIDATED`` is not a publication decision.
- Every candidate carries both a machine-readable scope and human-readable
  evidence so validation does not have to re-read a binary image.
- The model provider may produce candidates, but it cannot author the
  envelope, the stable candidate identity or any auditor claim.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated
from uuid import UUID, uuid4

from pydantic import Field, StrictInt, field_validator, model_validator

from app.contracts.enums import (
    ContentClassification,
    ErrorSeverity,
    ExecutionStatus,
    PromotionScopeType,
    PromotionValidationStatus,
    ScopeCompleteness,
)
from app.contracts.envelope import ContractModel, ExecutionIssue

#: Version of the extraction output contract. Bumped independently of the
#: directory and model versions above.
EXTRACTION_SCHEMA_VERSIONS: frozenset[str] = frozenset({"1.0"})

#: Local identifier of a validated candidate revision (not a publication id).
CANDIDATE_VERSION = 1


class BenefitKind(StrEnum):
    """How the advertised benefit is delivered.

    ``DISCOUNT`` retains a price reduction/special price, ``BUNDLE`` combines
    quantities (1+1, 2+1, set), ``GIFT`` is an unconditional free item, and
    ``COUPON`` describes a conditional voucher or payment condition.  A
    coupon is not automatically a price because value may be conditional.
    """

    DISCOUNT = "DISCOUNT"
    BUNDLE = "BUNDLE"
    GIFT = "GIFT"
    COUPON = "COUPON"


class CheckOutcome(StrEnum):
    """Per-check result used by the validator.

    ``REJECT`` is a hard contradiction with the source (for example, an
    impossible benefit).  ``REVIEW`` means the evidence is insufficient or
    ambiguous and must not be treated as a failure without human review.
    """

    PASS = "PASS"
    REVIEW = "REVIEW"
    REJECT = "REJECT"


class EvidenceAnchor(ContractModel):
    """A source span cited by a candidate field.

    ``target`` is a ``ContentBlock.block_id`` or, for image-only evidence, an
    image id present in ``ContentEvidence.images``.  The quote is retained for
    review and audit; it never overrides the canonical extracted value.

    ``item_index``, when present, ties a price or quantity anchor to one
    extracted line item; this prevents an evidence quote for one item being
    reused as the proof for another item in a multi-item offer.
    """

    target: str = Field(min_length=1)
    quote: str = Field(min_length=1)
    field: str | None = None
    item_index: Annotated[int, Field(ge=0)] | None = None


class ExtractedItem(ContractModel):
    """One purchasable line of a candidate; amounts are KRW integers."""

    name: str | None = None
    benefit_kind: BenefitKind
    list_price_krw: Annotated[int, Field(ge=0)] | None = None
    sale_price_krw: Annotated[int, Field(ge=0)] | None = None
    #: For a bundle, how many units the buyer pays for; free units are
    #: ``free_quantity``.  Pure price discounts leave both unset.
    purchase_quantity: Annotated[int, Field(ge=1)] | None = None
    free_quantity: Annotated[int, Field(ge=0)] | None = None
    #: A percentage quoted by the source.  It is *not* trusted; the validator
    #: recomputes arithmetic from the observed prices.
    claimed_discount_percent: Annotated[int, Field(ge=0, le=100)] | None = None
    unresolved_fields: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _validate_quantity_relationship(self) -> ExtractedItem:
        if self.free_quantity is not None and self.free_quantity == 0:
            raise ValueError("free_quantity=0 carries no information")
        if self.free_quantity is not None and self.purchase_quantity is None:
            raise ValueError("free_quantity requires a purchase_quantity")
        if self.purchase_quantity is not None and self.free_quantity is None:
            raise ValueError("purchase_quantity requires free_quantity")
        return self


class OcrFragment(ContractModel):
    """A recognised image region with a confidence, not an OCR verdict."""

    text: str = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)
    bbox: tuple[float, float, float, float] | None = None
    polygon: tuple[tuple[float, float], ...] = ()

    @model_validator(mode="after")
    def _coordinate_requirement(self) -> OcrFragment:
        if self.bbox is None and not self.polygon:
            raise ValueError("an OCR fragment needs a bbox or a polygon")
        if self.bbox is not None:
            left, top, right, bottom = self.bbox
            if right < left or bottom < top:
                raise ValueError("bbox must have non-negative width and height")
        if self.polygon and len(self.polygon) < 3:
            raise ValueError("polygon needs at least three points")
        return self


class OcrResult(ContractModel):
    """The output of one OCR provider for one image."""

    image_id: str = Field(min_length=1)
    image_hash: str | None = None
    fragments: tuple[OcrFragment, ...] = ()
    provider_id: str | None = None
    provider_version: str | None = None
    model_id: str | None = None
    model_version: str | None = None


class PromotionCandidateDraft(ContractModel):
    """One extraction-model event proposal, before stable identity assignment."""

    title: str | None = None
    items: tuple[ExtractedItem, ...] = ()
    start_at: datetime | None = None
    end_at: datetime | None = None
    time_windows: tuple[str, ...] = ()
    conditions: tuple[str, ...] = ()
    scope_type: PromotionScopeType = PromotionScopeType.UNKNOWN
    excluded_store_labels: tuple[str, ...] = ()
    scope_complete: ScopeCompleteness = ScopeCompleteness.UNKNOWN
    unresolved_fields: tuple[str, ...] = ()
    evidence: tuple[EvidenceAnchor, ...] = ()

    @field_validator("time_windows", "conditions", "excluded_store_labels")
    @classmethod
    def _no_blank_strings(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not item.strip() for item in value):
            raise ValueError("must not contain blank items")
        return value

    @model_validator(mode="after")
    def _quantity_scope_consistency(self) -> PromotionCandidateDraft:
        labels = self.excluded_store_labels
        if labels and self.scope_type is PromotionScopeType.ALL_STORES:
            raise ValueError("all-store scope cannot also list excluded stores")
        return self


class PromotionCandidate(PromotionCandidateDraft):
    """A stable, owned candidate produced for one content version."""

    candidate_id: UUID = Field(default_factory=uuid4)
    version: Annotated[StrictInt, Field(ge=1)] = CANDIDATE_VERSION
    # Optional brand attribution, populated by trusted enrichment before
    # matching.  It is not a model-supplied field and is only an applicability
    # guard; the promotion's own brand decision still needs evidence.
    brand_id: UUID | None = None
    # The extractor writes this binding; a model proposal cannot invent it.
    # They are optional on the draft so extraction tests and pre-extraction
    # drafts remain simple, while production candidates always carry them.
    content_id: UUID | None = None
    content_version: Annotated[StrictInt, Field(ge=1)] | None = None
    content_hash: str | None = Field(default=None, min_length=1)


class PromotionExtractionResult(ContractModel):
    """The output of one extraction run.

    Zero candidates is a valid successful extraction (the spec's
    "조사·추출 성공, 대상 없음"), distinct from an execution failure.
    """

    content_id: UUID
    content_hash: str | None = Field(default=None, min_length=1)
    classification: ContentClassification
    candidates: tuple[PromotionCandidate, ...] = ()
    unresolved_fields: tuple[str, ...] = ()
    issues: tuple[ExecutionIssue, ...] = ()
    ocr_results: tuple[OcrResult, ...] = ()
    model_id: str = Field(min_length=1)
    model_version: str = Field(min_length=1)
    extractor_version: str = Field(min_length=1)
    schema_version: str = Field(default="1.0", min_length=1)
    execution_status: ExecutionStatus = ExecutionStatus.SUCCESS

    @field_validator("unresolved_fields")
    @classmethod
    def _no_blank_unresolved(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not item.strip() for item in value):
            raise ValueError("must not contain blank items")
        return value

    @field_validator("schema_version")
    @classmethod
    def _supported_schema_version(cls, value: str) -> str:
        if value not in EXTRACTION_SCHEMA_VERSIONS:
            raise ValueError(
                f"unsupported schema_version {value!r}; "
                f"supported versions: {sorted(EXTRACTION_SCHEMA_VERSIONS)}"
            )
        return value


class ValidationCheck(ContractModel):
    """A single deterministic or evidence-based validator check."""

    code: str = Field(min_length=1)
    outcome: CheckOutcome
    detail: str | None = None
    evidence_refs: tuple[str, ...] = ()


class ValidationIssue(ContractModel):
    """A blocking or advisory finding attached to a validation result.

    ``blocking=False`` records an observation that does not by itself change
    the status; it must not be mistaken for a silent pass.
    """

    code: str = Field(min_length=1)
    severity: ErrorSeverity
    detail: str
    blocking: bool = True
    evidence_refs: tuple[str, ...] = ()


class PromotionValidationResult(ContractModel):
    """Outcome of validating one candidate against its source evidence."""

    candidate_id: UUID
    candidate_version: Annotated[StrictInt, Field(ge=1)]
    status: PromotionValidationStatus
    checks: tuple[ValidationCheck, ...]
    issues: tuple[ValidationIssue, ...] = ()
    evidence_refs: tuple[str, ...] = ()
    content_id: UUID | None = None
    content_version: Annotated[StrictInt, Field(ge=1)] | None = None
    content_hash: str | None = None
    validated_at: datetime
    validator_version: str = Field(min_length=1)
    rules_version: str = Field(min_length=1)


def extraction_idempotency_key(
    *,
    content_id: UUID,
    content_hash: str,
    content_version: int,
    schema_version: str,
    extractor_version: str,
    model_id: str,
    model_version: str,
) -> dict[str, str]:
    """Return the stable idempotency dimensions for one extraction run.

    The caller persists this as a UNIQUE key (or fingerprint).  A repeat with
    an identical tuple is a replay, while a model/schema/version change is a
    distinct run that must never overwrite the earlier result.
    """
    return {
        "content_id": str(content_id),
        "content_hash": content_hash,
        "content_version": str(content_version),
        "schema_version": schema_version,
        "extractor_version": extractor_version,
        "model_id": model_id,
        "model_version": model_version,
    }


def execution_issue(
    *,
    code: str,
    module: str,
    run_id,
    job_id,
    severity: ErrorSeverity = ErrorSeverity.MEDIUM,
    reason: str | None = None,
    retryable: bool = False,
    fingerprint: str | None = None,
) -> ExecutionIssue:
    """Build an engine issue in the shared envelope shape (no sensitive data)."""
    from datetime import UTC, datetime
    from uuid import uuid4

    if run_id is None:
        run_id = uuid4()
    if job_id is None:
        job_id = uuid4()
    return ExecutionIssue(
        event_id=uuid4(),
        job_id=job_id,
        run_id=run_id,
        module=module,
        error_code=code,
        severity=severity,
        occurred_at=datetime.now(UTC),
        retryable=retryable,
        fingerprint=fingerprint or f"{module}:{code}",
        redacted_context={"reason": reason} if reason else {},
    )


__all__ = [
    "CANDIDATE_VERSION",
    "EXTRACTION_SCHEMA_VERSIONS",
    "BenefitKind",
    "CheckOutcome",
    "EvidenceAnchor",
    "ExtractedItem",
    "PromotionCandidate",
    "PromotionCandidateDraft",
    "PromotionExtractionResult",
    "PromotionValidationResult",
    "ValidationCheck",
    "ValidationIssue",
    "execution_issue",
    "extraction_idempotency_key",
]

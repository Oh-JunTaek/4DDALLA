"""PromotionExtractor — permission-gated extraction of offer candidates.

The extractor is the orchestration layer around three replaceable evidence
sources: a deterministic HTML/text normaliser, an optional OCR provider, and a
structured extraction-model provider.  All three are injected; this module
never performs network I/O, calls a model process, or stores prompts.

The engine intentionally does not interpret prices or dates.  Those decisions
belong to the separate validator; extraction only produces a candidate with its
observable fields and an explicit set of unresolved fields.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Protocol, runtime_checkable
from uuid import UUID, uuid4

from pydantic import Field

from app.contracts.enums import (
    CollectionPermissionStatus,
    ContentClassification,
    ErrorSeverity,
    ExecutionStatus,
    PolicyPurpose,
    SourceIdentityStatus,
)
from app.contracts.envelope import ContractModel, ExecutionIssue
from app.discovery.providers import ProviderExecutionError
from app.discovery.source_monitor import normalize_html, normalize_text

from .content import (
    ContentAccessGrant,
    ContentBlockKind,
    ContentImage,
    ContentIntegrityError,
    ContentRepository,
    verify_content_integrity,
)
from .contracts import (
    OcrFragment,  # noqa: F401 - compatibility re-export
    OcrResult,
    PromotionCandidate,
    PromotionCandidateDraft,
    PromotionExtractionResult,
)

MODULE = "promotion_extraction"

ISSUE_SOURCE_IDENTITY_UNVERIFIED = "extraction.source_identity_unverified"
ISSUE_COLLECTION_PERMISSION = "extraction.collection_permission"
ISSUE_PROCESSING_PERMISSION = "extraction.processing_permission"
ISSUE_EXTERNAL_AI_TRANSFER = "extraction.external_ai_transfer_missing"
ISSUE_PROCESSING_PREFLIGHT = "extraction.processing_preflight_denied"
ISSUE_EVIDENCE_INTEGRITY = "extraction.evidence_integrity"
ISSUE_CONTENT_UNAVAILABLE = "extraction.content_unavailable"
ISSUE_PROVIDER_ERROR = "extraction.provider_error"
ISSUE_UNEXPECTED = "extraction.unexpected_error"
ISSUE_OCR_FAILED = "extraction.ocr_unavailable"
ISSUE_OCR_MISMATCHED_IMAGE = "extraction.ocr_image_mismatch"
ISSUE_OCR_MISMATCHED_HASH = "extraction.ocr_hash_mismatch"
ISSUE_OCR_EMPTY = "extraction.ocr_empty_result"
ISSUE_OCR_LOW_CONFIDENCE = "extraction.ocr_low_confidence"
ISSUE_EMPTY_CONTENT = "extraction.normalized_content_empty"
ISSUE_MODEL_RESPONSE_INVALID = "extraction.model_response_invalid"


class ProcessingExecutionMode(StrEnum):
    """Whether a provider runs locally or sends data across an external boundary."""

    LOCAL = "LOCAL"
    EXTERNAL = "EXTERNAL"


@dataclass(frozen=True, slots=True)
class GrantProcessingPreflight:
    """Default permission adapter for processors.

    It keeps the existing PROCESSING gate and adds the separate
    EXTERNAL_AI_TRANSFER purpose whenever a provider is not local.  A custom
    preflight can implement the same protocol; results are returned as an issue
    code (or ``None``) so this module does not decide policy prose itself.
    """

    grant: ContentAccessGrant

    def authorize(
        self,
        *,
        provider_id: str,
        execution_mode: ProcessingExecutionMode,
        purposes: tuple[PolicyPurpose, ...],
    ) -> str | None:
        if PolicyPurpose.PROCESSING not in purposes:
            return ISSUE_PROCESSING_PERMISSION
        if execution_mode is ProcessingExecutionMode.EXTERNAL and (
            PolicyPurpose.EXTERNAL_AI_TRANSFER not in purposes
        ):
            return ISSUE_EXTERNAL_AI_TRANSFER
        return None


@runtime_checkable
class ProcessingPreflight(Protocol):
    """A pre-call authority check for a model or OCR provider."""

    def authorize(
        self,
        *,
        provider_id: str,
        execution_mode: ProcessingExecutionMode,
        purposes: tuple[PolicyPurpose, ...],
    ) -> str | None:
        """Return an issue code for a denial, or ``None`` when allowed."""
        raise NotImplementedError


class TextExtractor(Protocol):
    """Convert one textual block to canonical visible-text form."""

    def extract_html(self, html: str) -> str:
        raise NotImplementedError

    def extract_text(self, text: str) -> str:
        raise NotImplementedError


class MarkupTextExtractor:
    """Token-free normalisation shared with SourceMonitor."""

    def extract_html(self, html: str) -> str:
        return normalize_html(html)

    def extract_text(self, text: str) -> str:
        return normalize_text(text)


@runtime_checkable
class OcrProvider(Protocol):
    """A replaceable OCR boundary.

    The provider receives an immutable image reference and returns its own
    region coordinates and confidence; it never writes into the evidence
    envelope and it is not asked to decide whether text is a promotion.
    """

    provider_id: str
    version: str

    def recognize(self, image: ContentImage) -> OcrResult:
        raise NotImplementedError


class ScriptedOcrProvider:
    """Deterministic OCR double: the value of a test fixture is not evidence."""

    def __init__(
        self,
        results: dict[str, OcrResult] | None = None,
        *,
        provider_id: str = "synthetic-ocr",
        version: str = "1.0.0",
    ) -> None:
        self.provider_id = provider_id
        self.version = version
        self._results = dict(results or {})
        self.calls: list[str] = []

    def recognize(self, image: ContentImage) -> OcrResult:
        self.calls.append(image.image_id)
        if image.image_id not in self._results:
            raise ProviderExecutionError(
                "synthetic OCR has no result for this image",
                provider_id=self.provider_id,
                error_code="synthetic_ocr_unavailable",
            )
        return self._results[image.image_id]


class ExtractionSegment(ContractModel):
    """One normalized piece of evidence presented to the structured model."""

    block_id: str
    kind: ContentBlockKind
    text: str = Field(min_length=1)


class ExtractionModelRequest(ContractModel):
    """All structural context the model may see; it cannot invent access."""

    content_id: UUID
    content_hash: str
    schema_version: str
    segments: tuple[ExtractionSegment, ...] = ()
    image_ids: tuple[str, ...] = ()
    image_fragments: tuple[tuple[str, str], ...] = ()


class ExtractionModelResponse(ContractModel):
    """One model response.  It is an input to validation, never a publication."""

    candidates: tuple[PromotionCandidateDraft, ...] = ()
    unresolved_fields: tuple[str, ...] = ()
    classification: ContentClassification = ContentClassification.UNDETERMINED


@runtime_checkable
class StructuredExtractionModel(Protocol):
    """Replaceable schema-aware extraction model."""

    provider_id: str
    version: str

    def extract(self, request: ExtractionModelRequest) -> ExtractionModelResponse:
        raise NotImplementedError


class ScriptedExtractionModel:
    """Deterministic test double; exhausted scripts fail explicitly."""

    def __init__(
        self,
        responses: list[ExtractionModelResponse] | tuple[ExtractionModelResponse, ...],
        *,
        provider_id: str = "synthetic-extraction",
        version: str = "1.0.0",
    ) -> None:
        self.provider_id = provider_id
        self.version = version
        self._responses = list(responses)
        self.requests: list[ExtractionModelRequest] = []

    def extract(self, request: ExtractionModelRequest) -> ExtractionModelResponse:
        self.requests.append(request)
        if not self._responses:
            raise ProviderExecutionError(
                "synthetic extraction model exhausted",
                provider_id=self.provider_id,
                error_code="synthetic_extraction_exhausted",
            )
        return self._responses.pop(0)


def _issue(
    code: str,
    *,
    run_id: UUID,
    job_id: UUID,
    reason: str,
    retryable: bool = False,
    severity: ErrorSeverity = ErrorSeverity.MEDIUM,
) -> ExecutionIssue:
    return ExecutionIssue(
        event_id=uuid4(),
        job_id=job_id,
        run_id=run_id,
        module=MODULE,
        error_code=code,
        severity=severity,
        occurred_at=datetime.now(UTC),
        retryable=retryable,
        fingerprint=f"{MODULE}:{code}",
        redacted_context={"reason": reason},
    )


class PromotionExtractor:
    """Run one extraction under a permission gate and a content hash check."""

    def __init__(
        self,
        repository: ContentRepository,
        extraction_model: StructuredExtractionModel,
        *,
        extractor_version: str = "1.0.0",
        text_extractor: TextExtractor | None = None,
        ocr_provider: OcrProvider | None = None,
        model_processing_mode: ProcessingExecutionMode = ProcessingExecutionMode.LOCAL,
        ocr_processing_mode: ProcessingExecutionMode = ProcessingExecutionMode.LOCAL,
        processing_preflight: ProcessingPreflight | None = None,
        ocr_min_confidence: float = 0.5,
    ) -> None:
        if not 0.0 <= ocr_min_confidence <= 1.0:
            raise ValueError("ocr_min_confidence must be between zero and one")
        if not isinstance(model_processing_mode, ProcessingExecutionMode):
            raise TypeError("unknown model processing mode")
        if not isinstance(ocr_processing_mode, ProcessingExecutionMode):
            raise TypeError("unknown OCR processing mode")
        self._repository = repository
        self._model = extraction_model
        self._extractor_version = extractor_version
        self._text = text_extractor or MarkupTextExtractor()
        self._ocr = ocr_provider
        self._model_processing_mode = model_processing_mode
        self._ocr_processing_mode = ocr_processing_mode
        self._preflight = processing_preflight
        self._ocr_min_confidence = ocr_min_confidence

    def _processing_issue(
        self,
        provider_id: str,
        mode: ProcessingExecutionMode,
        access: ContentAccessGrant,
    ) -> str | None:
        if self._preflight is not None:
            return self._preflight.authorize(
                provider_id=provider_id,
                execution_mode=mode,
                purposes=access.permitted_purposes,
            )
        if (
            mode is ProcessingExecutionMode.EXTERNAL
            and PolicyPurpose.EXTERNAL_AI_TRANSFER not in access.permitted_purposes
        ):
            return ISSUE_EXTERNAL_AI_TRANSFER
        return None

    def execute(
        self,
        content_id: UUID,
        *,
        run_id: UUID | None = None,
        job_id: UUID | None = None,
    ) -> PromotionExtractionResult:
        if run_id is None:
            run_id = uuid4()
        if job_id is None:
            job_id = uuid4()
        base = {
            "content_id": content_id,
            "model_id": self._model.provider_id,
            "model_version": self._model.version,
            "extractor_version": self._extractor_version,
            "schema_version": "1.0",
        }
        try:
            evidence = self._repository.get(content_id)
        except ProviderExecutionError as exc:
            return PromotionExtractionResult(
                **base,
                classification=ContentClassification.UNDETERMINED,
                issues=[
                    _issue(
                        exc.error_code,
                        run_id=run_id,
                        job_id=job_id,
                        reason="content repository raised a structured error",
                        retryable=exc.retryable,
                    )
                ],
                execution_status=ExecutionStatus.FAILED,
            )
        except Exception:  # noqa: BLE001 - bounded provider boundary
            return PromotionExtractionResult(
                **base,
                classification=ContentClassification.UNDETERMINED,
                issues=[
                    _issue(
                        ISSUE_UNEXPECTED,
                        run_id=run_id,
                        job_id=job_id,
                        reason="content repository failed; no message propagated",
                    )
                ],
                execution_status=ExecutionStatus.FAILED,
            )

        if evidence is None:
            return PromotionExtractionResult(
                **base,
                classification=ContentClassification.UNDETERMINED,
                issues=[
                    _issue(
                        ISSUE_CONTENT_UNAVAILABLE,
                        run_id=run_id,
                        job_id=job_id,
                        reason="the requested content version has not been supplied",
                    )
                ],
                execution_status=ExecutionStatus.FAILED,
            )

        access = evidence.access
        gate_issues: list[ExecutionIssue] = []
        if access.identity_status is not SourceIdentityStatus.VERIFIED:
            gate_issues.append(
                _issue(
                    ISSUE_SOURCE_IDENTITY_UNVERIFIED,
                    run_id=run_id,
                    job_id=job_id,
                    reason="officiality is not VERIFIED; extraction was not attempted",
                )
            )
        if access.collection_permission is not CollectionPermissionStatus.ALLOWED:
            gate_issues.append(
                _issue(
                    ISSUE_COLLECTION_PERMISSION,
                    run_id=run_id,
                    job_id=job_id,
                    reason="collection permission is not ALLOWED; extraction was not attempted",
                )
            )
        if not access.has_processing_permission:
            gate_issues.append(
                _issue(
                    ISSUE_PROCESSING_PERMISSION,
                    run_id=run_id,
                    job_id=job_id,
                    reason="the current policy does not grant PROCESSING",
                )
            )
        model_authorization = self._processing_issue(
            self._model.provider_id,
            self._model_processing_mode,
            access,
        )
        if model_authorization is not None:
            gate_issues.append(
                _issue(
                    model_authorization,
                    run_id=run_id,
                    job_id=job_id,
                    reason="the model provider was not authorized for this payload",
                    retryable=False,
                )
            )
        if gate_issues:
            return PromotionExtractionResult(
                **base,
                content_hash=evidence.content_hash,
                classification=ContentClassification.UNDETERMINED,
                issues=gate_issues,
                execution_status=ExecutionStatus.RESTRICTED,
            )

        try:
            verify_content_integrity(evidence)
        except ContentIntegrityError:
            return PromotionExtractionResult(
                **base,
                content_hash=evidence.content_hash,
                classification=ContentClassification.UNDETERMINED,
                issues=[
                    _issue(
                        ISSUE_EVIDENCE_INTEGRITY,
                        run_id=run_id,
                        job_id=job_id,
                        reason="the supplied blocks do not reproduce the declared content hash",
                    )
                ],
                execution_status=ExecutionStatus.FAILED,
            )

        segments: list[ExtractionSegment] = []
        for block in evidence.blocks:
            try:
                text = (
                    self._text.extract_html(block.text)
                    if block.kind is ContentBlockKind.HTML
                    else self._text.extract_text(block.text)
                )
            except (ValueError, TypeError):
                continue
            if not isinstance(text, str) or not text.strip():
                continue
            segments.append(
                ExtractionSegment(block_id=block.block_id, kind=block.kind, text=text)
            )

        # OCR is deliberately optional: a page may contain no image, and a
        # failed OCR route must not erase otherwise valid text evidence.
        ocr_errors: list[ExecutionIssue] = []
        ocr_results: list[OcrResult] = []
        low_confidence_fields: set[str] = set()
        if self._ocr is not None:
            for image in evidence.images:
                if self._processing_issue(
                    self._ocr.provider_id,
                    self._ocr_processing_mode,
                    evidence.access,
                ):
                    ocr_errors.append(
                        _issue(
                            ISSUE_PROCESSING_PREFLIGHT,
                            run_id=run_id,
                            job_id=job_id,
                            reason="the OCR provider was not authorized for this payload",
                        )
                    )
                    continue
                try:
                    ocr_result = self._ocr.recognize(image)
                except ProviderExecutionError as exc:
                    ocr_errors.append(
                        _issue(
                            ISSUE_OCR_FAILED,
                            run_id=run_id,
                            job_id=job_id,
                            reason="OCR provider could not read this image; text evidence remains usable",
                            retryable=exc.retryable,
                        )
                    )
                    continue
                if ocr_result.image_id != image.image_id:
                    ocr_errors.append(
                        _issue(
                            ISSUE_OCR_MISMATCHED_IMAGE,
                            run_id=run_id,
                            job_id=job_id,
                            reason="OCR returned evidence for a different image",
                        )
                    )
                    continue
                if (
                    ocr_result.image_hash is not None
                    and ocr_result.image_hash != image.sha256
                ):
                    ocr_errors.append(
                        _issue(
                            ISSUE_OCR_MISMATCHED_HASH,
                            run_id=run_id,
                            job_id=job_id,
                            reason="OCR evidence does not bind to the supplied image hash",
                        )
                    )
                    continue
                if not ocr_result.fragments:
                    ocr_errors.append(
                        _issue(
                            ISSUE_OCR_EMPTY,
                            run_id=run_id,
                            job_id=job_id,
                            reason="OCR returned no readable fragments for this image",
                        )
                    )
                    continue
                if any(
                    fragment.confidence < self._ocr_min_confidence
                    for fragment in ocr_result.fragments
                ):
                    low_confidence_fields.add("ocr.low_confidence")
                    ocr_errors.append(
                        _issue(
                            ISSUE_OCR_LOW_CONFIDENCE,
                            run_id=run_id,
                            job_id=job_id,
                            reason="OCR fragments below the configured confidence floor",
                            severity=ErrorSeverity.LOW,
                        )
                    )
                ocr_results.append(ocr_result)
                segments.extend(
                    ExtractionSegment(
                        block_id=f"ocr:{ocr_result.image_id}",
                        kind=ContentBlockKind.TEXT,
                        text=fragment.text,
                    )
                    for fragment in ocr_result.fragments
                    if fragment.text.strip()
                )

        if not segments:
            return PromotionExtractionResult(
                **base,
                content_hash=evidence.content_hash,
                classification=ContentClassification.UNDETERMINED,
                issues=[
                    _issue(
                        ISSUE_EMPTY_CONTENT,
                        run_id=run_id,
                        job_id=job_id,
                        reason="all normalized text and OCR segments were empty",
                    ),
                    *ocr_errors,
                ],
                ocr_results=tuple(ocr_results),
                execution_status=ExecutionStatus.FAILED,
            )

        request = ExtractionModelRequest(
            content_id=content_id,
            content_hash=evidence.content_hash,
            schema_version="1.0",
            segments=tuple(segments),
            image_ids=tuple(image.image_id for image in evidence.images),
        )
        try:
            response = self._model.extract(request)
            if not isinstance(response, ExtractionModelResponse):
                return PromotionExtractionResult(
                    **base,
                    content_hash=evidence.content_hash,
                    classification=ContentClassification.UNDETERMINED,
                    issues=[
                        _issue(
                            ISSUE_MODEL_RESPONSE_INVALID,
                            run_id=run_id,
                            job_id=job_id,
                            reason="extraction provider returned an incompatible response",
                        ),
                        *ocr_errors,
                    ],
                    ocr_results=tuple(ocr_results),
                    execution_status=ExecutionStatus.FAILED,
                )
        except ProviderExecutionError as exc:
            return PromotionExtractionResult(
                **base,
                content_hash=evidence.content_hash,
                classification=ContentClassification.UNDETERMINED,
                issues=[
                    _issue(
                        exc.error_code,
                        run_id=run_id,
                        job_id=job_id,
                        reason="extraction provider raised a structured error",
                        retryable=exc.retryable,
                    )
                ]
                + ocr_errors,
                ocr_results=tuple(ocr_results),
                execution_status=ExecutionStatus.FAILED,
            )
        except Exception:  # noqa: BLE001 - bounded provider boundary
            return PromotionExtractionResult(
                **base,
                content_hash=evidence.content_hash,
                classification=ContentClassification.UNDETERMINED,
                issues=[
                    _issue(
                        ISSUE_UNEXPECTED,
                        run_id=run_id,
                        job_id=job_id,
                        reason="extraction provider raised an unexpected error",
                    )
                ]
                + ocr_errors,
                ocr_results=tuple(ocr_results),
                execution_status=ExecutionStatus.FAILED,
            )

        candidates = list(self._build_candidates(response.candidates))
        for candidate in candidates:
            candidate.content_id = content_id
            candidate.content_version = evidence.version_number
            candidate.content_hash = evidence.content_hash
        candidates = tuple(candidates)
        if (
            not candidates
            and response.classification is ContentClassification.UNDETERMINED
        ):
            classification = ContentClassification.NON_PROMOTION
        else:
            classification = response.classification
        unresolved = tuple(
            dict.fromkeys((*response.unresolved_fields, *sorted(low_confidence_fields)))
        )
        return PromotionExtractionResult(
            **base,
            content_hash=evidence.content_hash,
            classification=classification,
            candidates=candidates,
            unresolved_fields=unresolved,
            execution_status=ExecutionStatus.SUCCESS,
            issues=ocr_errors,
            ocr_results=tuple(ocr_results),
        )

    @staticmethod
    def _build_candidates(
        drafts: tuple[PromotionCandidateDraft, ...],
    ) -> tuple[PromotionCandidate, ...]:
        """Assign stable ids and collapse exact duplicate proposals."""
        seen: set[str] = set()
        candidates = []
        for draft in drafts:
            candidate = PromotionCandidate(
                **draft.model_dump(),
                candidate_id=uuid4(),
            )
            key = json.dumps(
                candidate.model_dump(mode="json", exclude={"candidate_id"}),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
            if digest in seen:
                continue
            seen.add(digest)
            candidates.append(candidate)
        return tuple(candidates)

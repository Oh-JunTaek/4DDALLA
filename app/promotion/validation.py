"""PromotionValidator — evidence-bound review of a candidate promotion.

The validator is the only module in this ticket allowed to emit
``VALIDATED``.  That status is narrower than "rejected nothing": unknown or
incomplete facts become ``REVIEW_REQUIRED`` so a human decides, while a
mathematically impossible offer remains a concrete rejection.

Everything here is a decision about one candidate and one version.  No decision
is cached, published, or converted into a store-availability claim.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime

from app.contracts.enums import (
    CollectionPermissionStatus,
    ErrorSeverity,
    PromotionScopeType,
    PromotionValidationStatus,
    ScopeCompleteness,
    SourceIdentityStatus,
)
from app.promotion.content import (
    ContentBlock,
    ContentBlockKind,
    ContentEvidence,
    normalized_block_text,
)
from app.promotion.contracts import (
    BenefitKind,
    CheckOutcome,
    PromotionCandidate,
    PromotionValidationResult,
    ValidationCheck,
    ValidationIssue,
)

RULE_VERSION = "1.0"


def discount_measure(
    list_price_krw: int | None,
    sale_price_krw: int | None,
) -> tuple[int, int] | None:
    """Return ``(absolute_discount, floored_whole_percent)``.

    The calculation uses integer division only.  A floor percentage is
    sufficient for "is this discount plausible?" checks; it is not presented
    to the caller as a precise commercial rate.
    """
    if list_price_krw is None or sale_price_krw is None:
        return None
    if list_price_krw <= 0 or sale_price_krw < 0 or sale_price_krw > list_price_krw:
        return None
    amount = list_price_krw - sale_price_krw
    return amount, (amount * 100) // list_price_krw


def _check(
    checks: list[ValidationCheck],
    code: str,
    outcome: CheckOutcome,
    detail: str,
    evidence: Iterable[str] = (),
) -> None:
    checks.append(
        ValidationCheck(
            code=code,
            outcome=outcome,
            detail=detail,
            evidence_refs=tuple(evidence),
        )
    )


class PromotionValidator:
    """Deterministic checks; calendar and medical logic are deliberately absent."""

    def __init__(
        self,
        *,
        validator_version: str = "1.0.0",
        rules_version: str = RULE_VERSION,
    ) -> None:
        self._validator_version = validator_version
        self._rules_version = rules_version

    def validate(
        self,
        candidate: PromotionCandidate,
        evidence: ContentEvidence,
        *,
        validated_at: datetime | None = None,
    ) -> PromotionValidationResult:
        checks: list[ValidationCheck] = []

        if evidence.access.identity_status is not SourceIdentityStatus.VERIFIED:
            _check(
                checks,
                "officiality.review_required",
                CheckOutcome.REVIEW,
                "source identity is not VERIFIED; the candidate cannot be confirmed",
            )
        if (
            evidence.access.collection_permission
            is not CollectionPermissionStatus.ALLOWED
        ):
            _check(
                checks,
                "permission.collection_denied",
                CheckOutcome.REVIEW,
                "collection permission is not ALLOWED",
            )
        if "PROCESSING" not in {
            purpose.value for purpose in evidence.access.permitted_purposes
        }:
            _check(
                checks,
                "permission.processing_missing",
                CheckOutcome.REVIEW,
                "the current policy does not grant PROCESSING",
            )

        if not candidate.items:
            _check(
                checks,
                "offer.no_purchasable_item",
                CheckOutcome.REJECT,
                "the candidate does not identify a product or menu item",
            )

        has_measurable_benefit = False
        has_coupon_condition = False
        has_discount_claim = False
        has_partial_sale_price = False
        prices_uniform = True
        for item in candidate.items:
            if item.benefit_kind is BenefitKind.COUPON:
                has_coupon_condition = True
            if item.free_quantity:
                has_measurable_benefit = True
            if item.benefit_kind is BenefitKind.BUNDLE and not item.free_quantity:
                _check(
                    checks,
                    "bundle.quantity_missing",
                    CheckOutcome.REVIEW,
                    "the bundle does not state how many units are free",
                )
            if item.benefit_kind is BenefitKind.GIFT and not item.free_quantity:
                _check(
                    checks,
                    "gift.quantity_missing",
                    CheckOutcome.REVIEW,
                    "the gift item does not declare the free quantity",
                )

            list_price = item.list_price_krw
            sale_price = item.sale_price_krw
            if item.claimed_discount_percent is not None:
                has_discount_claim = True
            if list_price is None or sale_price is None:
                if (list_price is not None) != (sale_price is not None):
                    prices_uniform = False
                if sale_price is not None:
                    has_partial_sale_price = True
                continue

            if sale_price < list_price:
                has_measurable_benefit = True
                if item.claimed_discount_percent is not None:
                    measure = discount_measure(list_price, sale_price)
                    if (
                        measure is not None
                        and abs(item.claimed_discount_percent - measure[1]) > 1
                    ):
                        _check(
                            checks,
                            "pricing.discount_rate_mismatch",
                            CheckOutcome.REVIEW,
                            "the claimed percentage is not consistent with the observed prices",
                        )
            elif sale_price == list_price:
                if item.benefit_kind is BenefitKind.DISCOUNT:
                    prices_uniform = False
                    _check(
                        checks,
                        "pricing.no_price_reduction",
                        CheckOutcome.REVIEW,
                        "a discount item is paired with equal ordinary and sale prices",
                    )
            else:
                if item.benefit_kind not in (
                    BenefitKind.COUPON,
                    BenefitKind.BUNDLE,
                    BenefitKind.GIFT,
                ):
                    _check(
                        checks,
                        "pricing.sale_above_reference",
                        CheckOutcome.REJECT,
                        "the sale price exceeds the ordinary price for a discount item",
                    )

        if not prices_uniform:
            _check(
                checks,
                "pricing.incomplete_evidence",
                CheckOutcome.REVIEW,
                "at least one item supplies only one of the two price fields",
            )

        if not has_measurable_benefit:
            if has_coupon_condition:
                _check(
                    checks,
                    "value.unquantified_coupon",
                    CheckOutcome.REVIEW,
                    "a coupon item carries no standalone price reduction that can be checked",
                )
            elif has_discount_claim:
                _check(
                    checks,
                    "value.discount_pct_unquantified",
                    CheckOutcome.REVIEW,
                    "a percentage discount is claimed without a price pair to compute it",
                )
            elif has_partial_sale_price:
                _check(
                    checks,
                    "pricing.normal_price_unresolved",
                    CheckOutcome.REVIEW,
                    "a sale price is present without a normal price; the discount can be shown but not computed",
                )
            else:
                _check(
                    checks,
                    "benefit.no_concrete_discount",
                    CheckOutcome.REJECT,
                    "the candidate has neither a free item nor a lower sale price",
                )

        if not candidate.evidence:
            _check(
                checks,
                "evidence.missing",
                CheckOutcome.REVIEW,
                "the candidate contains no field-level evidence anchor",
            )
        else:
            for anchor in candidate.evidence:
                block = next(
                    (
                        candidate_block
                        for candidate_block in evidence.blocks
                        if candidate_block.block_id == anchor.target
                    ),
                    None,
                )
                if block is None:
                    if any(
                        image.image_id == anchor.target for image in evidence.images
                    ):
                        _check(
                            checks,
                            "evidence.image_without_ocr",
                            CheckOutcome.REVIEW,
                            "an image anchor is referenced but no OCR text was supplied",
                        )
                    else:
                        _check(
                            checks,
                            "evidence.target_unknown",
                            CheckOutcome.REVIEW,
                            f"the anchor target {anchor.target!r} is not part of the content version",
                        )
                    continue
                excerpt = normalized_block_text(
                    ContentBlock(
                        block_id=block.block_id,
                        kind=ContentBlockKind(block.kind),
                        text=anchor.quote,
                    )
                )
                if excerpt and excerpt in normalized_block_text(block):
                    continue
                _check(
                    checks,
                    "evidence.quote_not_found",
                    CheckOutcome.REVIEW,
                    "the quoted excerpt was not found in the declared block",
                )
        if candidate.unresolved_fields:
            _check(
                checks,
                "evidence.unresolved_fields",
                CheckOutcome.REVIEW,
                "the extracted candidate marks fields as unresolved",
            )

        period_reasons: list[str] = []
        if candidate.start_at is None and candidate.end_at is None:
            period_reasons.append("the offer has no readable start or end")
        elif candidate.start_at is None or candidate.end_at is None:
            period_reasons.append("the period has an unresolved boundary")
        elif candidate.end_at < candidate.start_at:
            period_reasons.append("declared end precedes declared start")
        if period_reasons:
            _check(
                checks,
                "validation.period_ambiguous",
                CheckOutcome.REVIEW,
                "; ".join(period_reasons),
            )

        if candidate.scope_type is PromotionScopeType.UNKNOWN:
            _check(
                checks,
                "store.scope_unknown",
                CheckOutcome.REVIEW,
                "the applicable store scope is not determinable",
            )
        if candidate.scope_complete is ScopeCompleteness.INCOMPLETE:
            _check(
                checks,
                "store.excluded_incomplete",
                CheckOutcome.REVIEW,
                "the exclusion list is incomplete; absence of a name is not proof of inclusion",
            )
        if (
            candidate.scope_type is PromotionScopeType.ALL_EXCEPT
            and not candidate.excluded_store_labels
        ):
            _check(
                checks,
                "store.exclusion_unnamed",
                CheckOutcome.REVIEW,
                "an all-except scope is declared without any excluded store label",
            )
        if (
            candidate.scope_type is PromotionScopeType.ALL_STORES
            and candidate.excluded_store_labels
        ):
            # The parse contract rejects this combination; keeping the check
            # here makes an externally constructed object fail closed too.
            _check(
                checks,
                "store.scope_inconsistent",
                CheckOutcome.REVIEW,
                "excluded names are attached to an all-store scope",
            )

        issues: list[ValidationIssue] = []
        for check in checks:
            if check.outcome is CheckOutcome.PASS:
                continue
            issues.append(
                ValidationIssue(
                    code=check.code,
                    severity=ErrorSeverity.HIGH
                    if check.outcome is CheckOutcome.REJECT
                    else ErrorSeverity.MEDIUM,
                    detail=check.detail,
                    blocking=check.outcome is CheckOutcome.REJECT,
                    evidence_refs=check.evidence_refs,
                )
            )

        if any(check.outcome is CheckOutcome.REJECT for check in checks):
            status = PromotionValidationStatus.REJECTED
        elif any(check.outcome is CheckOutcome.REVIEW for check in checks):
            status = PromotionValidationStatus.REVIEW_REQUIRED
        else:
            status = PromotionValidationStatus.VALIDATED

        return PromotionValidationResult(
            candidate_id=candidate.candidate_id,
            candidate_version=candidate.version,
            status=status,
            checks=tuple(checks),
            issues=tuple(issues),
            evidence_refs=tuple(
                dict.fromkeys(anchor.target for anchor in candidate.evidence)
            ),
            validated_at=validated_at or datetime.now(UTC),
            validator_version=self._validator_version,
            rules_version=self._rules_version,
        )

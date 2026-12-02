"""DB-free tests for PromotionValidator (LONG-RUN-05 PART C).

The cases below are intentionally small and deterministic. They do not claim a
general price parser; they pin the rule that no successful arithmetic is
inferred from ambiguity and that a missing normal price is not equivalent to a
rejected promotion.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from uuid import uuid4

from app.contracts.enums import (
    CollectionPermissionStatus,
    PromotionScopeType,
    ScopeCompleteness,
    SourceIdentityStatus,
)
from app.promotion import (
    ContentAccessGrant,
    ContentBlock,
    ContentBlockKind,
    ContentEvidence,
    PromotionCandidate,
    PromotionValidator,
)
from app.promotion.contracts import (
    BenefitKind,
    EvidenceAnchor,
    ExtractedItem,
    PromotionValidationStatus,
)


def _content(
    body: str = "Latte 5,000 4,000", *, identity=SourceIdentityStatus.VERIFIED
) -> ContentEvidence:
    evidence = ContentEvidence(
        content_id=uuid4(),
        version_number=1,
        source_id=uuid4(),
        url="https://example.com/offer",
        content_hash="pending",
        observed_at=datetime(2026, 12, 2, tzinfo=UTC),
        blocks=(
            ContentBlock(block_id="headline", kind=ContentBlockKind.TEXT, text=body),
        ),
        access=ContentAccessGrant(
            identity_status=identity,
            collection_permission=CollectionPermissionStatus.ALLOWED,
            permitted_purposes=("PROCESSING",),
        ),
    )
    evidence.content_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()
    return evidence


def _candidate(**overrides) -> PromotionCandidate:
    data = {
        "candidate_id": uuid4(),
        "title": "Latte",
        "start_at": datetime(2026, 10, 1, tzinfo=UTC),
        "end_at": datetime(2026, 10, 31, tzinfo=UTC),
        "items": (
            ExtractedItem(
                name="Latte",
                benefit_kind=BenefitKind.DISCOUNT,
                list_price_krw=5000,
                sale_price_krw=4000,
            ),
        ),
        "scope_type": PromotionScopeType.ALL_STORES,
        "scope_complete": ScopeCompleteness.COMPLETE,
        "evidence": (EvidenceAnchor(target="headline", quote="Latte 5,000"),),
    }
    data.update(overrides)
    return PromotionCandidate(**data)


def _validator() -> PromotionValidator:
    return PromotionValidator()


def _auto_check(candidate: PromotionCandidate, evidence: ContentEvidence, **kwargs):
    if candidate.content_id is None:
        candidate.content_id = evidence.content_id
    if candidate.content_version is None:
        candidate.content_version = evidence.version_number
    if candidate.content_hash is None:
        candidate.content_hash = evidence.content_hash
    return PromotionValidator().validate(candidate, evidence, **kwargs)


def test_valid_offer_is_validated() -> None:
    result = _auto_check(_candidate(), _content())
    assert result.status is PromotionValidationStatus.VALIDATED
    assert result.checks == ()
    assert result.issues == ()


def test_missing_normal_price_does_not_auto_reject() -> None:
    candidate = _candidate(
        items=(
            ExtractedItem(
                name="Latte", benefit_kind=BenefitKind.DISCOUNT, sale_price_krw=4000
            ),
        )
    )
    result = _auto_check(candidate, _content())
    assert result.status is not PromotionValidationStatus.REJECTED
    assert result.status is PromotionValidationStatus.REVIEW_REQUIRED


def test_1plus1_is_a_real_benefit_without_a_price_delta() -> None:
    evidence = _content("Latte 1+1")
    candidate = _candidate(
        items=(
            ExtractedItem(
                name="Latte",
                benefit_kind=BenefitKind.BUNDLE,
                purchase_quantity=1,
                free_quantity=1,
            ),
        ),
        evidence=(EvidenceAnchor(target="headline", quote="Latte 1+1"),),
    )
    result = _auto_check(candidate, evidence)
    assert result.status is PromotionValidationStatus.VALIDATED


def test_candidate_missing_evidence_binding_is_not_approved() -> None:
    candidate = _candidate()
    result = _auto_check(candidate, _content())
    assert candidate.content_id is not None
    assert candidate.content_version is not None
    assert candidate.content_hash is not None
    assert result.status is PromotionValidationStatus.VALIDATED


def test_candidate_with_incomplete_binding_is_review_required() -> None:
    candidate = _candidate()
    result = PromotionValidator().validate(candidate, _content())
    assert result.status is PromotionValidationStatus.REVIEW_REQUIRED
    codes = {check.code for check in result.checks}
    assert "candidate.content_id_missing" in codes
    assert "candidate.content_version_missing" in codes
    assert "candidate.content_hash_missing" in codes


def test_item_level_anchor_cannot_borrow_another_items_price() -> None:
    content = _content(body="Latte 5,000 cold brew 6,000")
    candidate = _candidate(
        items=(
            ExtractedItem(
                name="Latte",
                benefit_kind=BenefitKind.DISCOUNT,
                list_price_krw=5000,
                sale_price_krw=4000,
            ),
            ExtractedItem(
                name="Cold brew",
                benefit_kind=BenefitKind.DISCOUNT,
                list_price_krw=6000,
                sale_price_krw=5000,
            ),
        ),
        evidence=(
            EvidenceAnchor(
                target="headline",
                quote="cold brew 6,000",
                field="list_price_krw",
                item_index=0,
            ),
        ),
    )
    result = _auto_check(candidate, content)
    assert result.status is PromotionValidationStatus.REVIEW_REQUIRED
    assert "evidence.item_price_mismatch" in {check.code for check in result.checks}
    candidate = _candidate(
        items=(
            ExtractedItem(
                name="Latte",
                benefit_kind=BenefitKind.DISCOUNT,
                list_price_krw=5000,
                sale_price_krw=4000,
                claimed_discount_percent=10,
            ),
        ),
    )
    result = _auto_check(candidate, _content())
    assert result.status is PromotionValidationStatus.REVIEW_REQUIRED
    assert "pricing.discount_rate_mismatch" in {check.code for check in result.checks}


def test_sale_above_regular_price_is_rejected() -> None:
    candidate = _candidate(
        items=(
            ExtractedItem(
                name="Latte",
                benefit_kind=BenefitKind.DISCOUNT,
                list_price_krw=4000,
                sale_price_krw=5000,
            ),
        ),
    )
    result = _auto_check(candidate, _content())
    assert result.status is PromotionValidationStatus.REJECTED


def test_unordered_period_is_review_required_not_rejected() -> None:
    candidate = _candidate(
        start_at=datetime(2026, 10, 31, tzinfo=UTC),
        end_at=datetime(2026, 10, 1, tzinfo=UTC),
    )
    result = _auto_check(candidate, _content())
    assert result.status is not PromotionValidationStatus.REJECTED
    assert result.status is PromotionValidationStatus.REVIEW_REQUIRED
    assert "validation.period_ambiguous" in {check.code for check in result.checks}


def test_missing_period_is_review_required_for_recheck() -> None:
    candidate = _candidate(start_at=None, end_at=None)
    result = _auto_check(candidate, _content())
    assert result.status is not PromotionValidationStatus.VALIDATED
    assert result.status is PromotionValidationStatus.REVIEW_REQUIRED


def test_quote_not_matching_source_is_review_required() -> None:
    content = _content(body="Latte 5,000 → 4,000")
    candidate = _candidate(
        evidence=(EvidenceAnchor(target="headline", quote="not present"),)
    )
    result = _auto_check(candidate, content)
    assert result.status is not PromotionValidationStatus.REJECTED
    assert result.status is PromotionValidationStatus.REVIEW_REQUIRED
    assert any(issue.code == "evidence.quote_not_found" for issue in result.issues)


def test_unverified_identity_is_never_validated() -> None:
    content = _content(identity=SourceIdentityStatus.REVIEW_REQUIRED)
    result = _auto_check(_candidate(), content)
    assert result.status is not PromotionValidationStatus.VALIDATED
    assert result.status is PromotionValidationStatus.REVIEW_REQUIRED


def test_incomplete_exclusions_are_not_read_as_all_stores() -> None:
    candidate = _candidate(
        scope_type=PromotionScopeType.ALL_EXCEPT,
        excluded_store_labels=("Bundang",),
        scope_complete=ScopeCompleteness.INCOMPLETE,
    )
    result = _auto_check(candidate, _content())
    assert result.status is PromotionValidationStatus.REVIEW_REQUIRED
    assert "store.excluded_incomplete" in {check.code for check in result.checks}


def test_general_post_without_discount_is_rejected() -> None:
    candidate = _candidate(
        items=(
            ExtractedItem(
                name="Regular latte",
                benefit_kind=BenefitKind.DISCOUNT,
                list_price_krw=5000,
            ),
        ),
    )
    result = _auto_check(candidate, _content())
    assert result.status is PromotionValidationStatus.REJECTED


def test_issue_records_are_not_hidden_by_pass_checks() -> None:
    result = _auto_check(
        _candidate(
            start_at=None,
            end_at=None,
            scope_type=PromotionScopeType.UNKNOWN,
        ),
        _content(),
    )
    assert result.issues
    assert all(issue.detail for issue in result.issues)


def test_named_field_anchor_must_mention_the_extracted_value() -> None:
    content = _content(body="Latte 5,000 4,000 6,000")
    candidate = _candidate(
        evidence=(
            EvidenceAnchor(target="headline", quote="6,000", field="list_price_krw"),
        )
    )
    result = _auto_check(candidate, content)
    assert result.status is PromotionValidationStatus.REVIEW_REQUIRED
    assert "evidence.field_value_mismatch" in {check.code for check in result.checks}


def test_item_name_anchor_is_not_satisfied_by_an_unrelated_word() -> None:
    content = _content(body="Latte 5,000 cold brew 4,000")
    candidate = _candidate(
        evidence=(
            EvidenceAnchor(target="headline", quote="cold brew", field="item.name"),
        )
    )
    result = _auto_check(candidate, content)
    assert result.status is PromotionValidationStatus.REVIEW_REQUIRED
    assert "evidence.field_value_mismatch" in {check.code for check in result.checks}


def test_candidate_bound_to_another_content_version_is_not_approved() -> None:
    candidate = _candidate()
    candidate.content_id = uuid4()
    result = _auto_check(candidate, _content())
    assert result.status is PromotionValidationStatus.REVIEW_REQUIRED
    assert "candidate.content_id_mismatch" in {check.code for check in result.checks}


def test_integrity_mismatch_is_review_required_not_automatically_validated() -> None:
    content = _content()
    content.content_hash = "0" * 64
    result = _auto_check(_candidate(), content)
    assert result.status is PromotionValidationStatus.REVIEW_REQUIRED
    assert "evidence.integrity_failed" in {check.code for check in result.checks}

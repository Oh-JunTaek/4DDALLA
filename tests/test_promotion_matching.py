"""DB-free tests for StorePromotionMatcher (LONG-RUN-06 PART B)."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from app.contracts.enums import (
    PromotionScopeType,
    PromotionValidationStatus,
    ScopeCompleteness,
    StoreApplicabilityStatus,
)
from app.promotion.contracts import (
    BenefitKind,
    ExtractedItem,
    PromotionCandidate,
    PromotionValidationResult,
)
from app.promotion.matching import (
    ManualApplicabilityDecision,
    StoreIdentityEvidence,
    StorePromotionMatcher,
)

_TEST_BRAND_ID = uuid4()


def _candidate(
    *,
    scope_type: PromotionScopeType = PromotionScopeType.ALL_STORES,
    excluded: tuple[str, ...] = (),
    scope_complete: ScopeCompleteness = ScopeCompleteness.COMPLETE,
    brand_id=None,
) -> PromotionCandidate:
    candidate = PromotionCandidate(
        title="Latte offer",
        items=(
            ExtractedItem(
                name="Latte",
                benefit_kind=BenefitKind.DISCOUNT,
                list_price_krw=5000,
                sale_price_krw=4000,
            ),
        ),
        scope_type=scope_type,
        excluded_store_labels=excluded,
        scope_complete=scope_complete,
        conditions=("멤버십 회원",),
        time_windows=("평일 11:00–18:00",),
    )
    if brand_id is None:
        brand_id = _TEST_BRAND_ID
    candidate.brand_id = brand_id
    return candidate


def _candidate_for_store(
    brand_id,
    *,
    scope_type: PromotionScopeType = PromotionScopeType.ALL_STORES,
) -> PromotionCandidate:
    return _candidate(scope_type=scope_type, brand_id=brand_id)


def _validation(
    candidate: PromotionCandidate, status=PromotionValidationStatus.VALIDATED
):
    return PromotionValidationResult(
        candidate_id=candidate.candidate_id,
        candidate_version=candidate.version,
        status=status,
        checks=(),
        validated_at=datetime(2026, 10, 20, tzinfo=UTC),
        validator_version="1.0.0",
        rules_version="1.0",
    )


def _store(
    store_id=None, *, name="Synthetic Store", brand_id=None
) -> StoreIdentityEvidence:
    if brand_id is None:
        brand_id = _TEST_BRAND_ID
    return StoreIdentityEvidence(
        store_id=store_id or uuid4(),
        display_name=name,
        brand_id=brand_id,
        identity_verified=True,
        evidence_refs=("store-identity-1",),
    )


def test_brand_wide_complete_scope_confirms() -> None:
    candidate = _candidate()
    result = StorePromotionMatcher().match(candidate, _validation(candidate), _store())
    assert result.status is StoreApplicabilityStatus.CONFIRMED
    assert not result.requires_review
    assert result.conditions == ("멤버십 회원",)
    assert result.time_windows == ("평일 11:00–18:00",)


def test_explicitly_excluded_label_is_excluded() -> None:
    candidate = _candidate(
        scope_type=PromotionScopeType.ALL_EXCEPT,
        excluded=("Excluded Store",),
    )
    result = StorePromotionMatcher().match(
        candidate, _validation(candidate), _store(name="Excluded Store")
    )
    assert result.status is StoreApplicabilityStatus.EXCLUDED
    assert not result.requires_review


def test_incomplete_exclusion_list_is_not_a_blanket_confirmation() -> None:
    candidate = _candidate(
        scope_type=PromotionScopeType.ALL_EXCEPT,
        excluded=("Excluded Store",),
        scope_complete=ScopeCompleteness.INCOMPLETE,
    )
    result = StorePromotionMatcher().match(
        candidate, _validation(candidate), _store(name="Other Store")
    )
    assert result.status is StoreApplicabilityStatus.UNCERTAIN
    assert result.requires_review


def test_selected_store_list_requires_an_explicit_label_match() -> None:
    candidate = _candidate(scope_type=PromotionScopeType.SELECTED_STORES)
    matcher = StorePromotionMatcher()
    unmatched = matcher.match(
        candidate, _validation(candidate), _store(name="Other Store")
    )
    matched = matcher.match(
        candidate,
        _validation(candidate),
        _store(name="Synthetic Store"),
        explicitly_included_labels=("Synthetic Store",),
    )
    assert unmatched.status is StoreApplicabilityStatus.UNCERTAIN
    assert matched.status is StoreApplicabilityStatus.CONFIRMED


def test_manual_confirmation_cannot_bypass_a_failed_approval_layer() -> None:
    candidate = _candidate()
    validation = _validation(
        candidate,
        status=PromotionValidationStatus.REVIEW_REQUIRED,
    )
    result = StorePromotionMatcher().match(
        candidate,
        validation,
        _store(),
        manual_decision=ManualApplicabilityDecision(
            status=StoreApplicabilityStatus.CONFIRMED,
            evidence_refs=("manager-review-1",),
        ),
    )
    assert result.status is StoreApplicabilityStatus.UNCERTAIN


def test_manual_exclusion_does_not_overturn_a_confirmed_scope() -> None:
    candidate = _candidate()
    result = StorePromotionMatcher().match(
        candidate,
        _validation(candidate),
        _store(),
        manual_decision=ManualApplicabilityDecision(
            status=StoreApplicabilityStatus.EXCLUDED,
            evidence_refs=("manager-review-1",),
        ),
    )
    assert result.status is StoreApplicabilityStatus.UNCERTAIN
    assert result.requires_review


def test_manual_confirmation_can_supply_the_missing_inclusion_fact() -> None:
    candidate = _candidate(scope_type=PromotionScopeType.SELECTED_STORES)
    result = StorePromotionMatcher().match(
        candidate,
        _validation(candidate),
        _store(name="Synthetic Store"),
        manual_decision=ManualApplicabilityDecision(
            status=StoreApplicabilityStatus.CONFIRMED,
            evidence_refs=("manager-review-2",),
        ),
    )
    assert result.status is StoreApplicabilityStatus.CONFIRMED
    assert "matching.manual_confirmation" in result.reason_codes
    assert set(result.evidence_refs) == {
        "store-identity-1",
        "manager-review-2",
    }


def test_independent_store_requires_an_explicit_official_source_link() -> None:
    candidate = _candidate()
    candidate.brand_id = None
    without_link = StorePromotionMatcher().match(
        candidate,
        _validation(candidate),
        StoreIdentityEvidence(
            store_id=uuid4(),
            display_name="Independent Store",
            brand_id=None,
            identity_verified=True,
        ),
    )
    assert without_link.status is StoreApplicabilityStatus.UNCERTAIN
    assert "matching.brand_identity_unverified" in without_link.reason_codes

    with_link = StorePromotionMatcher().match(
        candidate,
        _validation(candidate),
        StoreIdentityEvidence(
            store_id=uuid4(),
            display_name="Independent Store",
            brand_id=None,
            identity_verified=True,
            direct_store_identity_verified=True,
            evidence_refs=("source-store-link",),
        ),
    )
    assert with_link.status is StoreApplicabilityStatus.CONFIRMED


def test_manual_confirmation_without_evidence_leaves_uncertainty() -> None:
    candidate = _candidate(scope_type=PromotionScopeType.SELECTED_STORES)
    result = StorePromotionMatcher().match(
        candidate,
        _validation(candidate),
        _store(name="Synthetic Store"),
        manual_decision=ManualApplicabilityDecision(
            status=StoreApplicabilityStatus.CONFIRMED,
        ),
    )
    assert result.status is StoreApplicabilityStatus.UNCERTAIN
    assert "matching.manual_evidence_missing" in result.reason_codes
    candidate = _candidate()
    wrong_revision = PromotionValidationResult(
        candidate_id=uuid4(),
        candidate_version=candidate.version + 1,
        status=PromotionValidationStatus.VALIDATED,
        checks=(),
        validated_at=datetime(2026, 10, 20, tzinfo=UTC),
        validator_version="1.0.0",
        rules_version="1.0",
    )
    result = StorePromotionMatcher().match(candidate, wrong_revision, _store())
    assert result.status is StoreApplicabilityStatus.UNCERTAIN
    assert "matching.revision_mismatch" in result.reason_codes


def test_wrong_brand_cannot_confirm_a_brand_wide_scope() -> None:
    candidate = _candidate(brand_id=uuid4())
    result = StorePromotionMatcher().match(
        candidate, _validation(candidate), _store(brand_id=uuid4())
    )
    assert result.status is StoreApplicabilityStatus.UNCERTAIN
    assert "matching.brand_mismatch" in result.reason_codes


def test_missing_brand_identity_is_not_confirmation() -> None:
    candidate = _candidate(brand_id=None)
    result = StorePromotionMatcher().match(
        candidate, _validation(candidate), _store(brand_id=uuid4())
    )
    assert result.status is StoreApplicabilityStatus.UNCERTAIN
    assert "matching.brand_identity_unverified" in result.reason_codes


def test_unverified_store_identity_is_never_confirmed_even_with_manual_decision() -> (
    None
):
    store = StoreIdentityEvidence(
        store_id=uuid4(),
        display_name="Synthetic Store",
        brand_id=_TEST_BRAND_ID,
        identity_verified=False,
    )
    candidate = _candidate(brand_id=_TEST_BRAND_ID)
    result = StorePromotionMatcher().match(
        candidate,
        _validation(candidate),
        store,
        manual_decision=ManualApplicabilityDecision(
            status=StoreApplicabilityStatus.CONFIRMED,
            evidence_refs=("manager",),
        ),
    )
    assert result.status is StoreApplicabilityStatus.UNCERTAIN
    assert result.requires_review


def test_manual_uncertainty_does_not_preserve_a_complete_scope_confirmation() -> None:
    candidate = _candidate(brand_id=_TEST_BRAND_ID)
    result = StorePromotionMatcher().match(
        candidate,
        _validation(candidate),
        _store(),
        manual_decision=ManualApplicabilityDecision(
            status=StoreApplicabilityStatus.UNCERTAIN,
            evidence_refs=("manager-review-1",),
        ),
    )
    assert result.status is StoreApplicabilityStatus.UNCERTAIN
    assert not (result.status is StoreApplicabilityStatus.CONFIRMED)
    assert "matching.manual_uncertainty" in result.reason_codes


def test_manual_confirmation_cannot_overturn_an_explicit_exclusion() -> None:
    candidate = _candidate(
        scope_type=PromotionScopeType.ALL_EXCEPT,
        excluded=("Synthetic Store",),
        brand_id=_TEST_BRAND_ID,
    )
    result = StorePromotionMatcher().match(
        candidate,
        _validation(candidate),
        _store(),
        manual_decision=ManualApplicabilityDecision(
            status=StoreApplicabilityStatus.CONFIRMED,
            evidence_refs=("manager-review-2",),
        ),
    )
    assert result.status is StoreApplicabilityStatus.UNCERTAIN
    assert result.requires_review

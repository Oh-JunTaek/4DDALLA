"""DB-free tests for PublicationService (LONG-RUN-06 PART C)."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from app.contracts.enums import (
    PromotionScopeType,
    PromotionValidationStatus,
    PublicationBucket,
    ScopeCompleteness,
    StoreApplicabilityStatus,
)
from app.promotion.contracts import (
    BenefitKind,
    ExtractedItem,
    PromotionCandidate,
    PromotionValidationResult,
)
from app.promotion.matching import StoreApplicabilityResult
from app.promotion.publication import (
    PublicationContext,
    PublicationPermission,
    PublicationResult,
    PublicationService,
    StoreOperationalState,
)

_UNSET = object()


def _candidate(
    *,
    start_at: datetime | None,
    end_at: datetime | None,
    list_price: int | None = 5000,
    sale_price: int | None = 4000,
) -> PromotionCandidate:
    return PromotionCandidate(
        title="Latte offer",
        items=(
            ExtractedItem(
                name="Latte",
                benefit_kind=BenefitKind.DISCOUNT,
                list_price_krw=list_price,
                sale_price_krw=sale_price,
            ),
        ),
        start_at=start_at,
        end_at=end_at,
        time_windows=("평일 11:00–18:00",),
        conditions=("멤버십 회원",),
        scope_type=PromotionScopeType.ALL_STORES,
        scope_complete=ScopeCompleteness.COMPLETE,
    )


def _validation(candidate, status=PromotionValidationStatus.VALIDATED):
    return PromotionValidationResult(
        candidate_id=candidate.candidate_id,
        candidate_version=candidate.version,
        status=status,
        checks=(),
        validated_at=datetime(2026, 12, 1, tzinfo=UTC),
        validator_version="1.0.0",
        rules_version="1.0",
    )


def _applicability(candidate, store_id, status=StoreApplicabilityStatus.CONFIRMED):
    return StoreApplicabilityResult(
        candidate_id=candidate.candidate_id,
        candidate_version=candidate.version,
        store_id=store_id,
        brand_id=None,
        status=status,
        reason_codes=(),
        evidence_refs=("matching-1",),
    )


def _context(store_id, **overrides):
    data = {
        "store_id": store_id,
        "store_name": "Synthetic Store",
        "latitude": 37.3851,
        "longitude": 127.1233,
        "category": "카페",
        "operational_state": StoreOperationalState.OPEN,
        "emergency_blocked": False,
        "display_permission": PublicationPermission.GRANTED,
        "display_permission_expires_at": None,
        "cancelled": False,
        "period_unknown_approved": False,
        "revalidation_required": False,
        "source_url": "https://example.com/official-offer",
    }
    data.update(overrides)
    return PublicationContext(**data)


def _evaluate(
    *,
    start_at=_UNSET,
    end_at=_UNSET,
    now=None,
    applicability_status=StoreApplicabilityStatus.CONFIRMED,
    **context_overrides,
) -> PublicationResult:
    effective_start = (
        datetime(2026, 12, 1, tzinfo=UTC) if start_at is _UNSET else start_at
    )
    effective_end = datetime(2026, 12, 31, tzinfo=UTC) if end_at is _UNSET else end_at
    candidate = _candidate(start_at=effective_start, end_at=effective_end)
    store_id = uuid4()
    return PublicationService().evaluate(
        candidate,
        _validation(candidate),
        _applicability(candidate, store_id, applicability_status),
        _context(store_id=store_id, **context_overrides),
        now=now or datetime(2026, 12, 1, tzinfo=UTC),
    )


def test_active_confirmed_discount_projects_prices() -> None:
    result = _evaluate()
    assert result.bucket is PublicationBucket.CONFIRMED_LIST
    assert result.projection is not None
    projection = result.projection
    assert projection.store_id
    assert projection.store_name == "Synthetic Store"
    assert projection.promotion_id
    assert projection.list_price_krw == 5000
    assert projection.sale_price_krw == 4000
    assert projection.discount_amount_krw == 1000
    assert projection.discount_percent == 20
    assert projection.time_windows == ("평일 11:00–18:00",)
    assert projection.conditions == ("멤버십 회원",)
    assert projection.conditions
    assert projection.source_url == "https://example.com/official-offer"


def test_future_event_goes_to_the_upcoming_bucket() -> None:
    result = _evaluate(
        start_at=datetime(2026, 12, 10, tzinfo=UTC),
        end_at=datetime(2026, 12, 31, tzinfo=UTC),
    )
    assert result.bucket.value == "UPCOMING_LIST"
    assert result.promotion is None


def test_ended_event_is_hidden() -> None:
    result = _evaluate(
        start_at=datetime(2026, 12, 1, tzinfo=UTC),
        end_at=datetime(2026, 12, 1, tzinfo=UTC),
    )
    assert result.bucket.value == "HIDDEN"
    assert result.reasons == ("publication.period_ended",)


def test_uncertain_store_is_not_confirmed() -> None:
    result = _evaluate(applicability_status=StoreApplicabilityStatus.UNCERTAIN)
    assert result.bucket.value == "UNCERTAIN_LIST"
    assert result.projection is None
    assert result.reasons == ("publication.applicability_uncertain",)


def test_rebuild_clean_install() -> None:
    result = _evaluate(revalidation_required=True)
    assert result.bucket.value == "UNCERTAIN_LIST"
    assert "publication.revalidation_required" in result.reason_codes


def test_explicit_exclusion_is_hidden() -> None:
    result = _evaluate(applicability_status=StoreApplicabilityStatus.EXCLUDED)
    assert result.bucket.value == "HIDDEN"
    assert "publication.explicitly_excluded" in result.reasons


def test_review_required_event_is_not_automatically_hidden_as_a_price_hidden() -> None:
    candidate = _candidate(
        start_at=datetime(2026, 12, 1, tzinfo=UTC),
        end_at=datetime(2026, 12, 31, tzinfo=UTC),
    )
    store_id = uuid4()
    result = PublicationService().evaluate(
        candidate,
        _validation(candidate, status=PromotionValidationStatus.REVIEW_REQUIRED),
        _applicability(candidate, store_id),
        _context(store_id=store_id),
    )
    assert result.bucket.value == "HIDDEN"
    assert "publication.validation_not_validated" in result.reason_codes


def test_closed_and_emergency_stores_are_hidden() -> None:
    closed = _evaluate(operational_state=StoreOperationalState.CLOSED)
    blocked = _evaluate(emergency_blocked=True)
    assert closed.bucket.value == "HIDDEN"
    assert blocked.bucket.value == "HIDDEN"
    assert "publication.store_closed" in closed.reason_codes
    assert "publication.emergency_block" in blocked.reason_codes


def test_cancelled_and_not_granted_are_hidden() -> None:
    cancelled = _evaluate(cancelled=True)
    denied = _evaluate(display_permission=PublicationPermission.NOT_GRANTED)
    revoked = _evaluate(display_permission=PublicationPermission.REVOKED)
    assert cancelled.bucket.value == "HIDDEN"
    assert denied.bucket.value == "HIDDEN"
    assert revoked.bucket.value == "HIDDEN"


def test_expired_display_permission_is_hidden() -> None:
    result = _evaluate(display_permission_expires_at=datetime(2026, 11, 30, tzinfo=UTC))
    assert result.bucket.value == "HIDDEN"
    assert "publication.display_expired" in result.reason_codes


def test_unknown_store_state_is_not_publicly_available() -> None:
    result = _evaluate(operational_state=StoreOperationalState.UNKNOWN)
    assert result.bucket.value == "HIDDEN"
    assert "publication.store_state_unknown" in result.reason_codes


def test_unknown_period_is_neither_confirmed_nor_ended() -> None:
    result = _evaluate(start_at=None, end_at=None)
    assert result.bucket.value == "UNCERTAIN_LIST"
    assert "publication.period_incomplete" in result.reason_codes


def test_unresolved_time_window_is_not_confirmed() -> None:
    candidate = _candidate(
        start_at=datetime(2026, 12, 1, tzinfo=UTC),
        end_at=datetime(2026, 12, 31, tzinfo=UTC),
    )
    candidate.time_windows = ("멤버십 회원·금요일 추첨",)
    store_id = uuid4()
    result = PublicationService().evaluate(
        candidate,
        _validation(candidate),
        _applicability(candidate, store_id),
        _context(store_id=store_id),
        now=datetime(2026, 12, 5, tzinfo=UTC),
    )
    assert result.bucket.value == "UNCERTAIN_LIST"
    assert "publication.time_window_unresolved" in result.reason_codes


def test_operator_approved_unknown_period_can_be_confirmed() -> None:
    result = _evaluate(start_at=None, end_at=None, period_unknown_approved=True)
    assert result.bucket.value == "CONFIRMED_LIST"
    assert result.projection is not None
    assert result.projection.start_at is None
    assert result.projection.end_at is None


def test_partial_period_is_not_confirmed() -> None:
    result = _evaluate(start_at=datetime(2026, 12, 1, tzinfo=UTC), end_at=None)
    assert result.bucket.value == "UNCERTAIN_LIST"

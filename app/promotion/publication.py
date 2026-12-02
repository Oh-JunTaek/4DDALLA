"""PublicationService — the final, server-owned exposure decision.

This module never publishes to the network.  It turns a validated event, a
store applicability decision and a point-in-time store context into one public
bucket and (for the confirmed list only) a safe projection.  The decision is
stateless so callers can persist it through the separate publication-record
boundary; no raw OCR or model output is copied into the projection.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID

from pydantic import Field

from app.contracts.enums import (
    PromotionLifecycle,
    PromotionValidationStatus,
    PublicationBucket,
    StoreApplicabilityStatus,
)
from app.contracts.envelope import ContractModel
from app.promotion.contracts import (
    BenefitKind,
    PromotionCandidate,
    PromotionValidationResult,
)
from app.promotion.matching import StoreApplicabilityResult
from app.promotion.validation import discount_measure


class StoreOperationalState(StrEnum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"
    UNKNOWN = "UNKNOWN"


StoreOperationalStatus = StoreOperationalState

_TIME_WINDOW_RANGE_RE = re.compile(
    r"(\d{1,2}):(\d{2})\s*(?:-|–|—|~|～|to)\s*(\d{1,2}):(\d{2})"
)


def time_windows_are_unresolved(time_windows: tuple[str, ...]) -> bool:
    """Whether a declared window lacks a parseable HH:MM range."""
    return any(not _TIME_WINDOW_RANGE_RE.search(window) for window in time_windows)


class PublicationPermission(StrEnum):
    GRANTED = "GRANTED"
    NOT_GRANTED = "NOT_GRANTED"
    REVOKED = "REVOKED"


class PublicationContext(ContractModel):
    """Store-side and rights-side facts needed at one decision instant."""

    store_id: UUID
    store_name: str = Field(min_length=1)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)
    category: str | None = None
    operational_state: StoreOperationalState = StoreOperationalState.OPEN
    emergency_blocked: bool = False
    display_permission: PublicationPermission = PublicationPermission.NOT_GRANTED
    display_permission_expires_at: datetime | None = None
    cancelled: bool = False
    period_unknown_approved: bool = False
    revalidation_required: bool = False
    source_url: str | None = None


class PublicOfferItem(ContractModel):
    """One purchasable line safe to show to a visitor."""

    name: str | None = None
    benefit_kind: BenefitKind
    list_price_krw: int | None = Field(default=None, ge=0)
    sale_price_krw: int | None = Field(default=None, ge=0)
    purchase_quantity: int | None = Field(default=None, ge=1)
    free_quantity: int | None = Field(default=None, ge=0)


class PublicDiscountProjection(ContractModel):
    """Projection-only view; it deliberately carries no reviewer or model data."""

    store_id: UUID
    store_name: str
    latitude: float | None = None
    longitude: float | None = None
    category: str | None = None
    promotion_id: UUID
    title: str | None = None
    items: tuple[PublicOfferItem, ...]
    list_price_krw: int | None = Field(default=None, ge=0)
    sale_price_krw: int | None = Field(default=None, ge=0)
    discount_percent: int | None = None
    discount_amount_krw: int | None = Field(default=None, ge=0)
    start_at: datetime | None = None
    end_at: datetime | None = None
    period_status: PromotionLifecycle = PromotionLifecycle.ACTIVE
    conditions: tuple[str, ...] = ()
    time_windows: tuple[str, ...] = ()
    applicability: StoreApplicabilityStatus = StoreApplicabilityStatus.CONFIRMED
    source_url: str | None = None
    verified_at: datetime


class PublicationResult(ContractModel):
    bucket: PublicationBucket
    projection: PublicDiscountProjection | None = None
    reason_codes: tuple[str, ...] = ()

    @property
    def promotion(self) -> PublicDiscountProjection | None:
        """Compatibility accessor for callers that name the projection an offer."""

        return self.projection

    @property
    def reasons(self) -> tuple[str, ...]:
        """Read-only alias used by readers that prefer the descriptive name."""

        return self.reason_codes


class PublicationService:
    """Deterministic, transaction-free publication decision."""

    def __init__(
        self,
        *,
        service_version: str = "1.0.0",
        rules_version: str = "1.0",
    ) -> None:
        self._service_version = service_version
        self._rules_version = rules_version

    def evaluate(
        self,
        candidate: PromotionCandidate,
        validation: PromotionValidationResult,
        applicability: StoreApplicabilityResult,
        context: PublicationContext,
        *,
        now: datetime | None = None,
    ) -> PublicationResult:
        """Return one bucket and an optional confirmed-projection."""

        current = now or datetime.now(UTC)
        if current.tzinfo is None or current.utcoffset() is None:
            raise ValueError("current time must be timezone-aware")

        reasons: list[str] = []
        revision_matches = (
            validation.candidate_id == candidate.candidate_id
            and validation.candidate_version == candidate.version
        )
        applicability_matches = (
            applicability.candidate_id == candidate.candidate_id
            and applicability.candidate_version == candidate.version
        )
        if not revision_matches:
            reasons.append("publication.candidate_revision_mismatch")
        if not applicability_matches:
            reasons.append("publication.applicability_revision_mismatch")
        if applicability.store_id != context.store_id:
            reasons.append("publication.store_mismatch")
        if validation.status is not PromotionValidationStatus.VALIDATED:
            reasons.append("publication.validation_not_validated")
        if applicability.status is StoreApplicabilityStatus.EXCLUDED:
            reasons.append("publication.explicitly_excluded")
        if context.operational_state is StoreOperationalState.CLOSED:
            reasons.append("publication.store_closed")
        elif context.operational_state is StoreOperationalState.UNKNOWN:
            reasons.append("publication.store_state_unknown")
        if context.emergency_blocked:
            reasons.append("publication.emergency_block")
        if context.cancelled:
            reasons.append("publication.cancelled")

        if context.display_permission is PublicationPermission.NOT_GRANTED:
            reasons.append("publication.display_not_granted")
        elif context.display_permission is PublicationPermission.REVOKED:
            reasons.append("publication.display_revoked")
        elif context.display_permission_expires_at is not None:
            if (
                context.display_permission_expires_at.tzinfo is None
                or context.display_permission_expires_at.utcoffset() is None
            ):
                raise ValueError("display permission expiry must be timezone-aware")
            if current >= context.display_permission_expires_at:
                reasons.append("publication.display_expired")

        if (
            not revision_matches
            or not applicability_matches
            or applicability.store_id != context.store_id
            or validation.status is not PromotionValidationStatus.VALIDATED
            or applicability.status is StoreApplicabilityStatus.EXCLUDED
            or context.operational_state is not StoreOperationalState.OPEN
            or context.emergency_blocked
            or context.cancelled
            or context.display_permission
            in (PublicationPermission.NOT_GRANTED, PublicationPermission.REVOKED)
            or "publication.display_expired" in reasons
        ):
            return PublicationResult(
                bucket=PublicationBucket.HIDDEN, reason_codes=tuple(reasons)
            )

        if candidate.end_at is not None and current >= candidate.end_at:
            reasons.append("publication.period_ended")
            return PublicationResult(
                bucket=PublicationBucket.HIDDEN, reason_codes=tuple(reasons)
            )

        if candidate.start_at is not None and candidate.start_at > current:
            return PublicationResult(bucket=PublicationBucket.UPCOMING_LIST)

        if candidate.start_at is None or candidate.end_at is None:
            if (
                candidate.start_at is None
                and candidate.end_at is None
                and context.period_unknown_approved
            ):
                pass
            else:
                reasons.append("publication.period_incomplete")
                return PublicationResult(
                    bucket=PublicationBucket.UNCERTAIN_LIST, reason_codes=tuple(reasons)
                )

        if context.revalidation_required:
            reasons.append("publication.revalidation_required")
            return PublicationResult(
                bucket=PublicationBucket.UNCERTAIN_LIST, reason_codes=tuple(reasons)
            )

        if applicability.status is StoreApplicabilityStatus.UNCERTAIN:
            reasons.append("publication.applicability_uncertain")
            return PublicationResult(
                bucket=PublicationBucket.UNCERTAIN_LIST, reason_codes=tuple(reasons)
            )

        if self._unresolved_time_windows(candidate.time_windows):
            reasons.append("publication.time_window_unresolved")
            return PublicationResult(
                bucket=PublicationBucket.UNCERTAIN_LIST, reason_codes=tuple(reasons)
            )

        projection = self._projection(candidate, applicability, context, validation)
        return PublicationResult(
            bucket=PublicationBucket.CONFIRMED_LIST,
            projection=projection,
            reason_codes=(),
        )

    @staticmethod
    def _same_price(items: tuple, field: str) -> int | None:
        values = [getattr(item, field) for item in items]
        if not values or any(value is None for value in values):
            return None
        first = values[0]
        if any(value != first for value in values[1:]):
            return None
        return int(first)

    def _projection(
        self,
        candidate: PromotionCandidate,
        applicability: StoreApplicabilityResult,
        context: PublicationContext,
        validation: PromotionValidationResult,
    ) -> PublicDiscountProjection:
        list_price = self._same_price(candidate.items, "list_price_krw")
        sale_price = self._same_price(candidate.items, "sale_price_krw")
        measure = (
            discount_measure(list_price, sale_price)
            if list_price is not None and sale_price is not None
            else None
        )
        return PublicDiscountProjection(
            store_id=context.store_id,
            store_name=context.store_name,
            latitude=context.latitude,
            longitude=context.longitude,
            category=context.category,
            promotion_id=candidate.candidate_id,
            title=candidate.title,
            items=tuple(
                PublicOfferItem(
                    name=item.name,
                    benefit_kind=item.benefit_kind,
                    list_price_krw=item.list_price_krw,
                    sale_price_krw=item.sale_price_krw,
                    purchase_quantity=item.purchase_quantity,
                    free_quantity=item.free_quantity,
                )
                for item in candidate.items
            ),
            list_price_krw=list_price,
            sale_price_krw=sale_price,
            discount_percent=measure[1] if measure is not None else None,
            discount_amount_krw=measure[0] if measure is not None else None,
            start_at=candidate.start_at,
            end_at=candidate.end_at,
            period_status=PromotionLifecycle.ACTIVE,
            conditions=tuple(candidate.conditions),
            time_windows=tuple(candidate.time_windows),
            applicability=applicability.status,
            source_url=context.source_url,
            verified_at=validation.validated_at,
        )

    @staticmethod
    def _unresolved_time_windows(time_windows: tuple[str, ...]) -> bool:
        """A window without a parseable clock range cannot be treated as open."""
        return time_windows_are_unresolved(time_windows)

"""StorePromotionMatcher — what is the status of one validated event at one store?

The matcher does not infer participation from a similar trade name.  It only
uses the internal store identity and the explicit scope facts in the validated
candidate.  A positive confirmation requires an explicit inclusion, a complete
brand-wide scope, or explicit positive evidence.  An incomplete exclusion list
is never interpreted as "all other stores".
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.contracts.enums import (
    PromotionScopeType,
    PromotionValidationStatus,
    ScopeCompleteness,
    StoreApplicabilityStatus,
)
from app.promotion.contracts import PromotionCandidate, PromotionValidationResult

REASON_REVISION_MISMATCH = "matching.revision_mismatch"
REASON_VALIDATION_NOT_VALIDATED = "matching.validation_not_validated"
REASON_IDENTITY_UNVERIFIED = "matching.store_identity_unverified"
REASON_BRAND_UNVERIFIED = "matching.brand_identity_unverified"
REASON_BRAND_MISMATCH = "matching.brand_mismatch"
REASON_SCOPE_UNKNOWN = "matching.scope_unknown"
REASON_SCOPE_INCOMPLETE = "matching.scope_incomplete"
REASON_EXCLUSION_INCOMPLETE = "matching.exclusion_list_incomplete"
REASON_EXCLUSION_UNITEMIZED = "matching.exclusion_list_unnamed"
REASON_NOT_IN_SELECTED_SET = "matching.store_not_in_selected_list"
REASON_REGION_UNRESOLVED = "matching.region_unresolved"
REASON_SCOPE_CONFLICT = "matching.included_and_excluded_conflict"
REASON_EXCLUDED = "matching.store_excluded"
REASON_CONFIRMED = "matching.store_confirmed"
REASON_MANUAL_CONFIRMED = "matching.manual_confirmation"
REASON_MANUAL_EVIDENCE_MISSING = "matching.manual_evidence_missing"
REASON_MANUAL_CONFLICT = "matching.manual_conflicts_with_scope"
REASON_MANUAL_EXCLUSION = "matching.manual_exclusion"
REASON_MANUAL_UNCERTAIN = "matching.manual_uncertainty"


@dataclass(frozen=True, slots=True)
class StoreIdentityEvidence:
    """Internal identity and provenance of the store being matched."""

    store_id: UUID
    display_name: str | None = None
    brand_id: UUID | None = None
    identity_verified: bool = True
    #: Set only when an official source has been authoritatively linked to this
    #: internal store (not merely a similar name).  This permits a single-store
    #: claim for an independent venue with no brand entity.
    direct_store_identity_verified: bool = False
    evidence_refs: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ManualApplicabilityDecision:
    """A human judgement that supplements, and is audited beside, evidence."""

    status: StoreApplicabilityStatus
    evidence_refs: tuple[str, ...] = ()
    decided_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class StoreApplicabilityResult:
    candidate_id: UUID
    candidate_version: int
    store_id: UUID
    brand_id: UUID | None
    status: StoreApplicabilityStatus
    reason_codes: tuple[str, ...]
    evidence_refs: tuple[str, ...]
    conditions: tuple[str, ...] = ()
    time_windows: tuple[str, ...] = ()
    requires_review: bool = False


class StorePromotionMatcher:
    """Deterministic point-in-time store applicability decision."""

    def match(
        self,
        candidate: PromotionCandidate,
        validation: PromotionValidationResult,
        store: StoreIdentityEvidence,
        *,
        explicitly_included_labels: tuple[str, ...] = (),
        manual_decision: ManualApplicabilityDecision | None = None,
    ) -> StoreApplicabilityResult:
        """Return CONFIRMED / UNCERTAIN / EXCLUDED without guessing a scope."""

        reason_codes: list[str] = []
        evidence: list[str] = list(store.evidence_refs)
        evidence.extend(validation.evidence_refs)
        if manual_decision is not None:
            evidence.extend(manual_decision.evidence_refs)

        revision_matches = (
            validation.candidate_id == candidate.candidate_id
            and validation.candidate_version == candidate.version
        )
        if not revision_matches:
            reason_codes.append(REASON_REVISION_MISMATCH)
        if validation.status is not PromotionValidationStatus.VALIDATED:
            reason_codes.append(REASON_VALIDATION_NOT_VALIDATED)
        if store.identity_verified is not True:
            reason_codes.append(REASON_IDENTITY_UNVERIFIED)

        brand_identity_known = (
            candidate.brand_id is not None and store.brand_id is not None
        )
        if not brand_identity_known:
            reason_codes.append(REASON_BRAND_UNVERIFIED)
        elif candidate.brand_id != store.brand_id:
            reason_codes.append(REASON_BRAND_MISMATCH)
        brand_match = brand_identity_known and candidate.brand_id == store.brand_id
        direct_identity = (
            store.direct_store_identity_verified
            and candidate.brand_id is None
            and store.brand_id is None
        )

        store_name = store.display_name
        excluded_label = next(
            (
                label
                for label in candidate.excluded_store_labels
                if store_name and _label_matches(store_name, (label,))
            ),
            None,
        )
        included_label = next(
            (
                label
                for label in explicitly_included_labels
                if store_name and _label_matches(store_name, (label,))
            ),
            None,
        )

        confirmed = False
        manual_excluded = False
        manual_uncertain = False
        manual_conflicts_with_exclusion = False

        if excluded_label is not None and included_label is not None:
            reason_codes.append(REASON_SCOPE_CONFLICT)
        elif excluded_label is not None:
            reason_codes.append(REASON_EXCLUDED)
        elif included_label is not None:
            # An explicit inclusion label alone is not identity proof: the
            # event and the store must still belong to the same verified brand,
            # unless an official-source direct link establishes the store.
            if brand_match or direct_identity:
                confirmed = True
                reason_codes.append(REASON_CONFIRMED)
            else:
                reason_codes.append(REASON_BRAND_MISMATCH)
        elif candidate.scope_type is PromotionScopeType.ALL_STORES:
            if candidate.scope_complete is ScopeCompleteness.COMPLETE and (
                brand_match or direct_identity
            ):
                confirmed = True
                reason_codes.append(REASON_CONFIRMED)
            elif candidate.scope_complete is not ScopeCompleteness.COMPLETE:
                reason_codes.append(REASON_SCOPE_INCOMPLETE)
            else:
                # A complete all-store scope without matching brand evidence
                # is not an applicability fact; it stays defensive.
                reason_codes.append(REASON_BRAND_UNVERIFIED)
        elif candidate.scope_type is PromotionScopeType.ALL_EXCEPT:
            if not candidate.excluded_store_labels:
                reason_codes.append(REASON_EXCLUSION_UNITEMIZED)
            elif candidate.scope_complete is ScopeCompleteness.COMPLETE:
                if brand_match or direct_identity:
                    confirmed = True
                    reason_codes.append(REASON_CONFIRMED)
                else:
                    reason_codes.append(REASON_BRAND_UNVERIFIED)
            else:
                reason_codes.append(REASON_EXCLUSION_INCOMPLETE)
        elif candidate.scope_type is PromotionScopeType.SELECTED_STORES:
            if included_label is None:
                reason_codes.append(REASON_NOT_IN_SELECTED_SET)
        elif candidate.scope_type is PromotionScopeType.REGIONAL:
            reason_codes.append(REASON_REGION_UNRESOLVED)
        else:
            reason_codes.append(REASON_SCOPE_UNKNOWN)

        if manual_decision is not None:
            if manual_decision.status is StoreApplicabilityStatus.EXCLUDED:
                manual_excluded = True
                if confirmed:
                    reason_codes.extend(
                        (REASON_SCOPE_CONFLICT, REASON_MANUAL_EXCLUSION)
                    )
                else:
                    reason_codes.append(REASON_MANUAL_EXCLUSION)
            elif manual_decision.status is StoreApplicabilityStatus.UNCERTAIN:
                # A human uncertainty checkpoint must not preserve a positive
                # status that the official evidence had not established on
                # its own.  Built-in block is released; only the manual
                # record remains.
                manual_uncertain = True
                reason_codes.append(REASON_MANUAL_UNCERTAIN)
            elif manual_decision.status is StoreApplicabilityStatus.CONFIRMED:
                if not revision_matches or store.identity_verified is not True:
                    reason_codes.append(REASON_MANUAL_EVIDENCE_MISSING)
                elif not brand_match and not direct_identity:
                    reason_codes.append(REASON_BRAND_UNVERIFIED)
                elif manual_decision.evidence_refs:
                    if excluded_label is not None:
                        manual_conflicts_with_exclusion = True
                    confirmed = True
                    reason_codes.append(REASON_MANUAL_CONFIRMED)
                else:
                    reason_codes.append(REASON_MANUAL_EVIDENCE_MISSING)

        # The approval layer decides whether an application can become
        # CONFIRMED.  Validation failure never creates a positive state.
        if (
            not revision_matches
            or validation.status is not PromotionValidationStatus.VALIDATED
            or (not brand_match and not direct_identity)
            or store.identity_verified is not True
        ):
            confirmed = False
        # A manual UNCERTAIN checkpoint means the applicable store is still in
        # review; it cannot leave an otherwise CONFIRMED scope untouched.
        if manual_uncertain:
            confirmed = False
        if (
            manual_excluded
            and (excluded_label is not None or confirmed)
            or manual_conflicts_with_exclusion
        ):
            status = StoreApplicabilityStatus.UNCERTAIN
        elif excluded_label is not None or manual_excluded:
            status = StoreApplicabilityStatus.EXCLUDED
        elif confirmed:
            status = StoreApplicabilityStatus.CONFIRMED
        else:
            status = StoreApplicabilityStatus.UNCERTAIN

        return StoreApplicabilityResult(
            candidate_id=candidate.candidate_id,
            candidate_version=candidate.version,
            store_id=store.store_id,
            brand_id=store.brand_id,
            status=status,
            reason_codes=tuple(dict.fromkeys(reason_codes)),
            evidence_refs=tuple(dict.fromkeys(evidence)),
            conditions=tuple(dict.fromkeys(candidate.conditions)),
            time_windows=tuple(dict.fromkeys(candidate.time_windows)),
            requires_review=status is StoreApplicabilityStatus.UNCERTAIN,
        )


def _label_matches(label: str, labels: tuple[str, ...]) -> bool:
    normalized = " ".join(label.casefold().split())
    return any(" ".join(item.casefold().split()) == normalized for item in labels)

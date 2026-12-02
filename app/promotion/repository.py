"""PostgreSQL implementations of the promotion repository boundary.

The engine modules depend on a small ``ContentRepository`` protocol.  This
module adapts the immutable ``ContentEvidence`` value object to a Postgres
transaction and stores extraction receipts, validation decisions and publication
records in separate tables.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.contracts.enums import (
    CollectionPermissionStatus,
    PolicyPurpose,
    PromotionValidationStatus,
    SourceIdentityStatus,
)
from app.db import models
from app.promotion.content import (
    ContentAccessGrant,
    ContentBlock,
    ContentBlockKind,
    ContentEvidence,
    ContentImage,
    verify_content_integrity,
)
from app.promotion.contracts import (
    PromotionCandidate,
    PromotionExtractionResult,
    PromotionValidationResult,
)
from app.promotion.matching import StoreApplicabilityResult
from app.promotion.publication import (
    PublicationBucket,
    PublicationResult,
    PublicDiscountProjection,
    time_windows_are_unresolved,
)


@dataclass(frozen=True, slots=True)
class StoredExtraction:
    run: Any
    candidates: tuple[Any, ...]


def _candidate_fingerprint(candidate: PromotionCandidate) -> str:
    payload = candidate.model_dump(mode="json")
    canonical = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _now_or(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return value


def _validated_projection(projection: Any) -> dict[str, Any] | None:
    """Return a strictly validated projection payload, or None if it cannot be shown.

    Revalidation uses the same Pydantic projection model that produced the value.
    Unknown fields and malformed nested items fail closed rather than leaking an
    internal field or rendering an invalid amount.
    """
    if not isinstance(projection, dict):
        return None
    try:
        validated = PublicDiscountProjection.model_validate(projection)
    except (ValidationError, TypeError, ValueError):
        return None
    return validated.model_dump(mode="json")


class PostgresContentRepository:
    """Load the latest durable content version as an immutable evidence object."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, content_id: UUID) -> ContentEvidence | None:
        row = self._session.get(models.ContentVersion, content_id)
        if row is None:
            return None
        try:
            return self._evidence(row)
        except (ValueError, TypeError):
            return None

    def _evidence(self, version: models.ContentVersion) -> ContentEvidence:
        source = self._session.get(models.SourceContent, version.source_content_id)
        if source is None:
            raise ValueError("source content row is missing")
        blocks = list(
            self._session.scalars(
                select(models.ContentBlock)
                .where(models.ContentBlock.content_version_id == version.id)
                .order_by(models.ContentBlock.ordinal)
            )
        )
        assets = list(
            self._session.scalars(
                select(models.ContentAsset)
                .where(models.ContentAsset.content_version_id == version.id)
                .order_by(models.ContentAsset.sha256)
            )
        )
        images = tuple(
            ContentImage(
                image_id=asset.sha256,
                sha256=asset.sha256,
                content_type=asset.content_type,
                byte_length=asset.byte_length,
                width=asset.width,
                height=asset.height,
            )
            for asset in assets
        )
        evidence = ContentEvidence(
            content_id=version.id,
            version_number=version.version_number,
            source_id=source.source_id,
            url=source.canonical_url,
            content_hash=version.content_hash,
            observed_at=version.observed_at,
            blocks=tuple(
                ContentBlock(
                    block_id=block.block_id,
                    kind=ContentBlockKind(block.block_kind),
                    text=block.block_text,
                )
                for block in blocks
            ),
            images=images,
            access=self._access_grant(version.id),
            extraction_schema_version="1.0",
        )
        verify_content_integrity(evidence)
        return evidence

    def _access_grant(self, version_id: UUID) -> ContentAccessGrant:
        now = datetime.now(UTC)
        rows = list(
            self._session.scalars(
                select(models.ContentAccessEvent)
                .where(
                    models.ContentAccessEvent.content_version_id == version_id,
                    models.ContentAccessEvent.granted_at <= now,
                )
                .order_by(
                    models.ContentAccessEvent.granted_at,
                    models.ContentAccessEvent.id,
                )
            )
        )
        # Postgres orders NULLs last by default for ASC; a revocation row must
        # be the latest decision even though its granted_at can be identical to
        # the grant it supersedes.  Put non-revoked rows first for equal times.
        rows.sort(
            key=lambda row: (
                row.granted_at,
                0 if row.revoked_at is None else 1,
                str(row.id),
            )
        )
        identity = SourceIdentityStatus.REVIEW_REQUIRED
        collection = CollectionPermissionStatus.UNKNOWN
        latest_by_purpose: dict[str, models.ContentAccessEvent] = {}
        for row in rows:
            if row.identity_status is not None:
                try:
                    identity = SourceIdentityStatus(row.identity_status)
                except ValueError:
                    pass
            if row.collection_permission is not None:
                try:
                    collection = CollectionPermissionStatus(row.collection_permission)
                except ValueError:
                    pass
            purpose = row.purpose
            if purpose:
                latest_by_purpose[purpose] = row

        purposes: set[PolicyPurpose] = set()
        for purpose in latest_by_purpose.values():
            if purpose.revoked_at is not None and purpose.revoked_at <= now:
                # A later revocation must not be undone by a still-valid older
                # grant for the same purpose.
                continue
            try:
                purposes.add(PolicyPurpose(purpose.purpose))
            except ValueError:
                continue
        return ContentAccessGrant(
            identity_status=identity,
            collection_permission=collection,
            permitted_purposes=tuple(sorted(purposes, key=lambda item: item.value)),
        )

    def save_version(
        self,
        *,
        source_id: UUID,
        url: str,
        content_hash: str,
        blocks: Iterable[ContentBlock],
        images: Iterable[ContentImage] = (),
        observed_at: datetime,
        external_content_id: str | None = None,
        version_number: int = 1,
    ) -> models.ContentVersion:
        source = self._session.get(models.Source, source_id)
        if source is None:
            raise ValueError("source row is missing")
        if observed_at.tzinfo is None or observed_at.utcoffset() is None:
            raise ValueError("observed_at must be timezone-aware")
        content = self._session.scalar(
            select(models.SourceContent).where(
                models.SourceContent.source_id == source_id,
                models.SourceContent.external_content_id == external_content_id,
            )
        )
        if content is None:
            content = models.SourceContent(
                id=uuid4(),
                source_id=source_id,
                external_content_id=external_content_id,
                canonical_url=url,
            )
            self._session.add(content)
            self._session.flush()
        version = models.ContentVersion(
            id=uuid4(),
            source_content_id=content.id,
            version_number=version_number,
            content_hash=content_hash,
            observed_at=observed_at,
        )
        self._session.add(version)
        self._session.flush()
        for ordinal, block in enumerate(blocks):
            self._session.add(
                models.ContentBlock(
                    id=uuid4(),
                    content_version_id=version.id,
                    block_id=block.block_id,
                    block_kind=block.kind.value,
                    ordinal=ordinal,
                    block_text=block.text,
                )
            )
        for image in images:
            self._session.add(
                models.ContentAsset(
                    id=uuid4(),
                    content_version_id=version.id,
                    sha256=image.sha256,
                    content_type=image.content_type,
                    byte_length=image.byte_length,
                    width=image.width,
                    height=image.height,
                )
            )
        self._session.flush()
        return version


class PromotionPersistence:
    """Save extraction receipts, revision decisions and publication records."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def record_extraction(
        self,
        result: PromotionExtractionResult,
        *,
        content_version_id: UUID,
        replace_failed: bool = False,
    ) -> StoredExtraction:
        existing = self._session.scalar(
            select(models.ExtractionRun)
            .where(
                models.ExtractionRun.input_content_version_id == content_version_id,
                models.ExtractionRun.content_hash == result.content_hash,
                models.ExtractionRun.extractor_version == result.extractor_version,
                models.ExtractionRun.schema_version == result.schema_version,
                models.ExtractionRun.model_id == result.model_id,
                models.ExtractionRun.model_version == result.model_version,
            )
            .order_by(models.ExtractionRun.finished_at.desc())
        )
        if (
            existing is not None
            and replace_failed
            and existing.execution_status in {"FAILED", "RESTRICTED"}
        ):
            # A failed attempt must not become a permanent idempotency hit for a
            # later successful retry (the first run's receipt remains immutable).
            existing = None
        if existing is not None:
            candidates = tuple(
                self._session.scalars(
                    select(models.ExtractionCandidate)
                    .where(models.ExtractionCandidate.run_id == existing.id)
                    .order_by(models.ExtractionCandidate.position)
                )
            )
            return StoredExtraction(existing, tuple(candidates))
        run = models.ExtractionRun(
            id=uuid4(),
            input_content_version_id=content_version_id,
            content_hash=result.content_hash,
            extractor_version=result.extractor_version,
            schema_version=result.schema_version,
            model_id=result.model_id,
            model_version=result.model_version,
            execution_status=result.execution_status.value,
            classification=result.classification.value,
            started_at=datetime.now(UTC),
            finished_at=datetime.now(UTC),
            error_code=result.issues[0].error_code if result.issues else None,
        )
        self._session.add(run)
        self._session.flush()
        candidate_rows: list[models.ExtractionCandidate] = []
        for position, candidate in enumerate(result.candidates):
            candidate_rows.append(
                models.ExtractionCandidate(
                    id=uuid4(),
                    run_id=run.id,
                    position=position,
                    candidate_fingerprint=_candidate_fingerprint(candidate),
                    payload=candidate.model_dump(mode="json"),
                )
            )
        self._session.add_all(candidate_rows)
        self._session.flush()
        return StoredExtraction(run, tuple(candidate_rows))

    def create_promotion_revision(
        self,
        candidate: PromotionCandidate,
        validation: PromotionValidationResult,
        *,
        content_version_id: UUID,
    ) -> tuple[models.Promotion, models.PromotionRevision]:
        fingerprint = _candidate_fingerprint(candidate)
        existing = self._session.scalar(
            select(models.PromotionRevision)
            .where(models.PromotionRevision.candidate_fingerprint == fingerprint)
            .order_by(models.PromotionRevision.revision_number.desc())
            .limit(1)
        )
        if existing is None:
            promotion = models.Promotion(id=uuid4())
            self._session.add(promotion)
            self._session.flush()
        else:
            promotion = existing.promotion
        latest = self._session.scalar(
            select(models.PromotionRevision.revision_number)
            .where(models.PromotionRevision.promotion_id == promotion.id)
            .order_by(models.PromotionRevision.revision_number.desc())
            .limit(1)
        )
        revision = models.PromotionRevision(
            id=uuid4(),
            promotion_id=promotion.id,
            revision_number=(latest or 0) + 1,
            candidate_json=candidate.model_dump(mode="json"),
            candidate_fingerprint=fingerprint,
            validation_status=validation.status.value,
            content_version_id=content_version_id,
            content_hash=validation.content_hash,
            validated_at=validation.validated_at,
            validator_version=validation.validator_version,
            rules_version=validation.rules_version,
        )
        self._session.add(revision)
        self._session.flush()
        return promotion, revision

    def record_publication(
        self,
        candidate: PromotionCandidate,
        validation: PromotionValidationResult,
        applicability: StoreApplicabilityResult,
        result: PublicationResult,
        *,
        promotion: models.Promotion,
        revision: models.PromotionRevision,
        store_id: UUID,
        now: datetime | None = None,
    ) -> models.PublicationRecord | None:
        evaluated_at = _now_or(now)
        projection = result.projection
        if projection is None:
            projection_payload = None
            projection_hash = None
        else:
            projection_payload = projection.model_dump(mode="json")
            digest = json.dumps(
                projection_payload,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            projection_hash = hashlib.sha256(digest.encode("utf-8")).hexdigest()
        decision_tag = projection_hash or "|".join(result.reason_codes)
        idempotency_key = f"{promotion.id}:{store_id}:{revision.id}:{result.bucket.value}:{decision_tag}"

        # Serialize decisions for this (store, promotion) pair.  This is a
        # transaction-scoped advisory lock; it is released at commit/rollback.
        lock_key = int.from_bytes(
            hashlib.sha256(f"{store_id}:{promotion.id}".encode()).digest()[:8],
            "big",
            signed=True,
        )
        self._session.execute(select(func.pg_advisory_xact_lock(lock_key)))
        if self._session.scalar(
            select(models.PublicationRecord.id).where(
                models.PublicationRecord.idempotency_key == idempotency_key
            )
        ):
            return None

        # Retire the previous current generation before inserting the new one.
        current_records = list(
            self._session.scalars(
                select(models.PublicationRecord).where(
                    models.PublicationRecord.store_id == store_id,
                    models.PublicationRecord.promotion_id == promotion.id,
                    models.PublicationRecord.retired_at.is_(None),
                )
            )
        )
        for current_record in current_records:
            current_record.retired_at = evaluated_at
        if current_records:
            # The partial unique index covers retired_at IS NULL; flush the
            # retirement before inserting the next current row.
            self._session.flush()

        record = models.PublicationRecord(
            id=uuid4(),
            promotion_id=promotion.id,
            store_id=store_id,
            promotion_revision_id=revision.id,
            bucket=result.bucket.value,
            reason_codes=list(result.reason_codes),
            projection=projection_payload,
            projection_hash=projection_hash,
            idempotency_key=idempotency_key,
            evaluated_at=evaluated_at,
        )
        self._session.add(record)
        self._session.flush()

        current = self._session.scalar(
            select(models.StorePromotion).where(
                models.StorePromotion.store_id == store_id,
                models.StorePromotion.promotion_id == promotion.id,
            )
        )
        if current is None and applicability is not None:
            self._session.add(
                models.StorePromotion(
                    id=uuid4(),
                    store_id=store_id,
                    promotion_id=promotion.id,
                    status=applicability.status.value,
                    reason_codes=list(applicability.reason_codes),
                    evidence_refs=list(applicability.evidence_refs),
                    decision_source="AUTO",
                )
            )
            self._session.flush()
        elif (
            current is not None
            and applicability is not None
            and current.decision_source != "MANUAL"
        ):
            current.status = applicability.status.value
            current.reason_codes = list(applicability.reason_codes)
            current.evidence_refs = list(applicability.evidence_refs)
        return record


def _distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6_371_000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(delta_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2) ** 2
    )
    return 2 * radius * math.asin(math.sqrt(a))


def find_published_projection(
    session: Session,
    *,
    store_id: UUID | None = None,
    center_latitude: float | None = None,
    center_longitude: float | None = None,
    radius_m: float | None = None,
    category: str | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Return currently publishable projection payloads sorted by proximity.

    A publication record is not itself an authorization.  Readers re-check the
    authoritative current DB state so a stale projection cannot survive a
    closure, emergency block, permission expiry, cancellation, newer revision,
    or rev-required transition.
    """
    statement = select(
        models.PublicationRecord.id,
        models.PublicationRecord.promotion_id,
        models.PublicationRecord.store_id,
        models.PublicationRecord.promotion_revision_id,
        models.PublicationRecord.projection,
        models.PublicationRecord.evaluated_at,
    ).where(
        models.PublicationRecord.bucket != PublicationBucket.HIDDEN.value,
        models.PublicationRecord.projection.is_not(None),
        models.PublicationRecord.retired_at.is_(None),
    )
    if store_id is not None:
        statement = statement.where(models.PublicationRecord.store_id == store_id)
    rows = list(session.execute(statement))
    if not rows:
        return []
    now = datetime.now(UTC)
    promotion_ids = {row.promotion_id for row in rows}
    store_ids = {row.store_id for row in rows}

    stores = {
        store.id: store
        for store in session.scalars(
            select(models.Store).where(models.Store.id.in_(store_ids))
        )
    }
    promotions = {
        promotion.id: promotion
        for promotion in session.scalars(
            select(models.Promotion).where(models.Promotion.id.in_(promotion_ids))
        )
    }
    display_states = {
        state.store_id: state
        for state in session.scalars(
            select(models.StoreDisplayState).where(
                models.StoreDisplayState.store_id.in_(store_ids)
            )
        )
    }
    current_applicability = {
        (applicability.store_id, applicability.promotion_id): applicability
        for applicability in session.scalars(
            select(models.StorePromotion).where(
                models.StorePromotion.store_id.in_(store_ids),
                models.StorePromotion.promotion_id.in_(promotion_ids),
            )
        )
    }
    revision_rows = list(
        session.scalars(
            select(models.PromotionRevision)
            .where(models.PromotionRevision.promotion_id.in_(promotion_ids))
            .order_by(
                models.PromotionRevision.promotion_id,
                models.PromotionRevision.revision_number.desc(),
            )
        )
    )
    latest_revisions: dict[UUID, models.PromotionRevision] = {}
    for revision in revision_rows:
        latest_revisions.setdefault(revision.promotion_id, revision)

    publications: list[dict[str, Any]] = []
    for row in rows:
        validated_projection = _validated_projection(row.projection)
        if validated_projection is None:
            continue
        if validated_projection.get("store_id") != str(row.store_id):
            continue

        store = stores.get(row.store_id)
        promotion = promotions.get(row.promotion_id)
        state = display_states.get(row.store_id)
        if store is None or promotion is None:
            continue
        if store.operational_status == "CLOSED":
            continue
        if state is None:
            # Permission, operational state and emergency status are unknown.
            continue
        if state.operational_state != "OPEN" or state.emergency_blocked:
            continue
        if state.display_permission != "GRANTED":
            continue
        if state.revalidation_required:
            continue
        if state.display_permission_expires_at is not None:
            expiry = state.display_permission_expires_at
            if expiry.tzinfo is None or expiry.utcoffset() is None or expiry <= now:
                continue

        current_judgment = current_applicability.get((row.store_id, row.promotion_id))
        if current_judgment is None or current_judgment.status != "CONFIRMED":
            continue

        revision = latest_revisions.get(row.promotion_id)
        if (
            revision is None
            or revision.id != row.promotion_revision_id
            or revision.validation_status != PromotionValidationStatus.VALIDATED.value
        ):
            continue
        if promotion.cancelled_at is not None and promotion.cancelled_at <= now:
            continue
        if time_windows_are_unresolved(validated_projection.get("time_windows", ())):
            continue

        if category is not None and validated_projection.get("category") != category:
            continue
        end_at = validated_projection.get("end_at")
        if end_at is not None:
            raw_end = str(end_at)
            try:
                parsed_end = datetime.fromisoformat(
                    raw_end[:-1] + "+00:00" if raw_end.endswith("Z") else raw_end
                )
            except ValueError:
                continue
            if parsed_end.tzinfo is None:
                parsed_end = parsed_end.replace(tzinfo=UTC)
            if parsed_end <= now:
                continue

        item = dict(validated_projection)
        if center_latitude is not None and center_longitude is not None:
            latitude = item.get("latitude")
            longitude = item.get("longitude")
            if latitude is None or longitude is None:
                continue
            distance = _distance_m(
                float(latitude), float(longitude), center_latitude, center_longitude
            )
            if radius_m is not None and distance > radius_m:
                continue
            item["distance_m"] = round(distance, 1)
        if row.evaluated_at is not None:
            item["publication_verified_at"] = row.evaluated_at.isoformat()
        publications.append(item)
    publications.sort(
        key=lambda item: (
            item.get("distance_m") is None,
            item.get("distance_m") or 0.0,
        )
    )
    if limit is not None and limit > 0:
        publications = publications[:limit]
    return publications

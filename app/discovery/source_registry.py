"""Operator-facing official-source registration and review boundary.

Registration is deliberately not an officiality or collection-authorisation
verdict.  A newly registered source is linked to exactly one internal brand or
store with ``REVIEW_REQUIRED`` identity status and ``UNKNOWN`` collection
permission.  Review changes are append-only audit events in
``source_evidence``; they do not erase the prior state.

No real URL is validated as official here.  A caller (or CLI wrapper) must
still supply the operator's review decision; this module only records it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.contracts.enums import CollectionPermissionStatus, SourceIdentityStatus
from app.db import models
from app.discovery.source_discovery import url_safety_issue
from app.promotion.queue import JobQueue


@dataclass(frozen=True, slots=True)
class SourceRegistration:
    source_id: UUID
    brand_id: UUID | None
    store_id: UUID | None
    channel_type: str
    canonical_url: str
    collection_permission: CollectionPermissionStatus
    identity_status: SourceIdentityStatus
    evidence_refs: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class SourceReviewResult:
    source_id: UUID
    identity_status: SourceIdentityStatus
    collection_permission: CollectionPermissionStatus
    identity_changed: bool
    permission_changed: bool
    evidence_refs: tuple[str, ...]


def register_official_source(
    session: Session,
    *,
    url: str,
    channel_type: str,
    method: str | None = None,
    brand_id: UUID | None = None,
    store_id: UUID | None = None,
    evidence_ref: str | None = None,
) -> SourceRegistration:
    """Record a candidate source; return labels without inferring approval."""
    if (brand_id is None) == (store_id is None):
        raise ValueError("exactly one brand_id or store_id is required")
    if url_safety_issue(url) is not None:
        raise ValueError("URL failed the static safety screen")
    source = models.Source(
        channel_type=channel_type,
        canonical_url=url,
        collection_permission=CollectionPermissionStatus.UNKNOWN.value,
        permitted_method=method,
    )
    session.add(source)
    session.flush()
    session.add(
        models.SourceLink(
            source_id=source.id,
            brand_id=brand_id,
            store_id=store_id,
            identity_status=SourceIdentityStatus.REVIEW_REQUIRED.value,
        )
    )
    if evidence_ref is not None:
        evidence_ref = evidence_ref.strip()
        if not evidence_ref:
            raise ValueError("evidence_ref must not be blank")
        session.add(
            models.SourceEvidence(
                source_id=source.id,
                evidence_type="MANUAL_SOURCE_REGISTRATION",
                evidence_ref=evidence_ref,
                verified_at=datetime.now(UTC),
            )
        )
    session.flush()
    return SourceRegistration(
        source_id=source.id,
        brand_id=brand_id,
        store_id=store_id,
        channel_type=channel_type,
        canonical_url=url,
        collection_permission=CollectionPermissionStatus.UNKNOWN,
        identity_status=SourceIdentityStatus.REVIEW_REQUIRED,
        evidence_refs=(evidence_ref,) if evidence_ref is not None else (),
    )


def review_official_source(
    session: Session,
    source_id: UUID,
    *,
    identity_status: SourceIdentityStatus | None = None,
    collection_permission: CollectionPermissionStatus | None = None,
    evidence_ref: str | None = None,
) -> SourceReviewResult:
    """Apply an explicit review decision and append an audit row.

    ``identity_status`` is authoritative for officiality; ``collection_permission``
    is authoritative for collection permission.  Omitting either leaves it
    unchanged.  The previous values are represented by the appended review
    event (never overwritten).
    """
    source = session.get(models.Source, source_id)
    link = session.scalar(
        select(models.SourceLink).where(models.SourceLink.source_id == source_id)
    )
    if source is None or link is None:
        raise ValueError("source does not exist or has no link target")
    previous_identity = link.identity_status
    previous_permission = source.collection_permission
    if collection_permission is not None:
        source.collection_permission = collection_permission.value
    if identity_status is not None:
        link.identity_status = identity_status.value

    event_refs: tuple[str, ...] = ()
    if evidence_ref is not None:
        evidence_ref = evidence_ref.strip()
        if not evidence_ref:
            raise ValueError("evidence_ref must not be blank")
        event_refs = (evidence_ref,)
        session.add(
            models.SourceEvidence(
                source_id=source_id,
                evidence_type="OPERATOR_REVIEW",
                evidence_ref=evidence_ref,
                verified_at=datetime.now(UTC),
            )
        )
    session.flush()
    return SourceReviewResult(
        source_id=source_id,
        identity_status=SourceIdentityStatus(link.identity_status),
        collection_permission=CollectionPermissionStatus(source.collection_permission),
        identity_changed=link.identity_status != previous_identity,
        permission_changed=source.collection_permission != previous_permission,
        evidence_refs=event_refs,
    )


def create_monitor_job(
    session: Session,
    source_id: UUID,
    *,
    job_type: str = "source_monitor",
    request_budget: int = 1,
) -> models.CollectionJob:
    """Create one idempotent monitoring job for an approved source.

    The job payload is keyed by source, not by each store row.  This prevents a
    brand-wide event page from being queued once per branch.  A source whose
    identity or collection permission is not fully approved is rejected; the
    caller must not convert an unresolved policy into a wait-forever job.
    """
    source = session.get(models.Source, source_id)
    if source is None:
        raise ValueError("source does not exist")
    link = session.scalar(
        select(models.SourceLink).where(models.SourceLink.source_id == source_id)
    )
    if link is None:
        raise ValueError("source has no linked brand or store")
    if link.identity_status != SourceIdentityStatus.VERIFIED.value:
        raise ValueError("source identity has not been verified")
    if source.collection_permission != CollectionPermissionStatus.ALLOWED.value:
        raise ValueError("source collection permission is not allowed")
    queue = JobQueue(session)
    payload = {
        "job_type": job_type,
        "source_id": str(source_id),
        "url": source.canonical_url,
        "channel_type": source.channel_type,
        "brand_id": str(link.brand_id) if link.brand_id else None,
        "store_id": str(link.store_id) if link.store_id else None,
        "identity_status": link.identity_status,
        "collection_permission": source.collection_permission,
        "request_budget": max(1, int(request_budget)),
    }
    return queue.enqueue(
        job_type=job_type,
        idempotency_key=f"{job_type}:{source_id}",
        payload=payload,
    )

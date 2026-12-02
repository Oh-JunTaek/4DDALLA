"""Local-first authorization and planning helpers for POC source collection.

The module intentionally performs no network I/O.  When a caller supplies an
explicitly approved fetcher, it can execute one collection job through the
existing worker; the CLI itself only prepares and inspects that boundary.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.contracts.enums import (
    CollectionPermissionStatus,
    PolicyPurpose,
    SourceIdentityStatus,
)
from app.db import models
from app.discovery.collection_worker import process_collection_job
from app.discovery.source_discovery import url_safety_issue
from app.discovery.source_registry import (
    create_monitor_job,
    grant_source_purpose,
    register_official_source,
    resolve_source_purposes,
    review_official_source,
)
from app.promotion.queue import JobQueue

REQUIRED_PURPOSES = (
    PolicyPurpose.COLLECTION,
    PolicyPurpose.STORAGE,
    PolicyPurpose.PROCESSING,
)


class PocError(ValueError):
    """A user-correctable authorization or configuration error."""


@dataclass(frozen=True, slots=True)
class RegisteredSource:
    source_id: str
    url: str
    channel_type: str
    identity_status: str
    collection_permission: str


@dataclass(frozen=True, slots=True)
class ReviewedSource:
    source_id: str
    identity_status: str
    collection_permission: str
    purposes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SourceSummary:
    source_id: str
    url: str
    channel_type: str
    identity_status: str
    collection_permission: str


@dataclass(frozen=True, slots=True)
class InspectedSource:
    source_id: str
    url: str
    channel_type: str
    method: str
    identity_status: str
    collection_permission: str
    purposes: tuple[str, ...]
    missing: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class DryRunPlan:
    source_id: str
    url: str
    method: str
    allowed: bool
    execution_key: str
    request_budget: int
    missing: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CollectResult:
    job_id: str
    status: str
    version_id: str | None
    extraction_job_id: str | None
    issues: tuple[str, ...]


def _uuid(value: str | UUID) -> UUID:
    return value if isinstance(value, UUID) else UUID(str(value))


def register_source(
    session: Session,
    *,
    url: str,
    channel_type: str,
    brand_id: str | UUID | None = None,
    store_id: str | UUID | None = None,
    method: str | None = None,
    evidence_ref: str | None = None,
) -> RegisteredSource:
    if (brand_id is None) == (store_id is None):
        raise PocError("exactly one --brand-id or --store-id is required")
    registration = register_official_source(
        session,
        url=url,
        channel_type=channel_type,
        method=method,
        brand_id=None if brand_id is None else _uuid(brand_id),
        store_id=None if store_id is None else _uuid(store_id),
        evidence_ref=evidence_ref,
    )
    return RegisteredSource(
        source_id=str(registration.source_id),
        url=url,
        channel_type=channel_type,
        identity_status=str(registration.identity_status),
        collection_permission=str(registration.collection_permission),
    )


def review_source(
    session: Session,
    *,
    source_id: str | UUID,
    verified: bool,
    collection_permission: str,
    purposes: tuple[str, ...] = REQUIRED_PURPOSES,
    evidence_ref: str | None = None,
    decided_by: str | None = None,
) -> ReviewedSource:
    source_id = _uuid(source_id)
    result = review_official_source(
        session,
        source_id,
        identity_status=(
            SourceIdentityStatus.VERIFIED
            if verified
            else SourceIdentityStatus.REVIEW_REQUIRED
        ),
        collection_permission=CollectionPermissionStatus(collection_permission.upper()),
        evidence_ref=evidence_ref,
    )
    for purpose in purposes:
        grant_source_purpose(
            session,
            source_id,
            purpose=PolicyPurpose(purpose) if isinstance(purpose, str) else purpose,
            allowed=collection_permission.upper() == "ALLOWED",
            evidence_ref=evidence_ref,
            decided_by=decided_by,
        )
    return ReviewedSource(
        source_id=str(source_id),
        identity_status=str(result.identity_status),
        collection_permission=str(result.collection_permission),
        purposes=tuple(
            p.value if isinstance(p, PolicyPurpose) else p for p in purposes
        ),
    )


def list_sources(
    session: Session,
    *,
    brand_id: str | UUID | None = None,
    store_id: str | UUID | None = None,
) -> tuple[SourceSummary, ...]:
    query = select(models.Source).order_by(models.Source.created_at)
    link = models.SourceLink
    query = query.join(link, link.source_id == models.Source.id)
    if brand_id is not None:
        query = query.where(link.brand_id == _uuid(brand_id))
    if store_id is not None:
        query = query.where(link.store_id == _uuid(store_id))
    rows = session.execute(query).scalars().all()
    summaries: list[SourceSummary] = []
    for source in rows:
        link_id = session.scalar(
            select(models.SourceLink).where(models.SourceLink.source_id == source.id)
        )
        summaries.append(
            SourceSummary(
                source_id=str(source.id),
                url=source.canonical_url,
                channel_type=source.channel_type,
                identity_status=str(link_id.identity_status) if link_id else "UNKNOWN",
                collection_permission=str(source.collection_permission),
            )
        )
    return tuple(summaries)


def inspect_source(
    session: Session,
    *,
    source_id: str | UUID,
    request_budget: int = 1,
    execution_key: str | None = None,
) -> InspectedSource:
    source_id = _uuid(source_id)
    source = session.get(models.Source, source_id)
    link = session.scalar(
        select(models.SourceLink).where(models.SourceLink.source_id == source_id)
    )
    if source is None or link is None:
        raise PocError("source does not exist or is not linked")
    purposes = resolve_source_purposes(session, source_id, purposes=REQUIRED_PURPOSES)
    missing: list[str] = []
    if link.identity_status != SourceIdentityStatus.VERIFIED.value:
        missing.append("officiality_not_verified")
    if source.collection_permission != CollectionPermissionStatus.ALLOWED.value:
        missing.append("collection_permission_not_allowed")
    if url_safety_issue(source.canonical_url) is not None:
        missing.append("url_safety_issue")
    method = str(source.permitted_method or "HTML")
    if method not in {"HTML", "OFFICIAL_API", "RSS"}:
        missing.append("method_not_allowed")
    if request_budget < 1:
        missing.append("invalid_request_budget")
    if not purposes.get(PolicyPurpose.COLLECTION):
        missing.append("collection_purpose_missing")
    if not purposes.get(PolicyPurpose.STORAGE):
        missing.append("storage_purpose_missing")
    return InspectedSource(
        source_id=str(source_id),
        url=source.canonical_url,
        channel_type=source.channel_type,
        method=method,
        identity_status=str(link.identity_status),
        collection_permission=str(source.collection_permission),
        purposes=tuple(p.value for p in REQUIRED_PURPOSES if purposes.get(p)),
        missing=tuple(missing),
    )


def dry_run(
    session: Session,
    *,
    source_id: str | UUID,
    request_budget: int = 1,
    execution_key: str | None = None,
) -> DryRunPlan:
    source_id = _uuid(source_id)
    inspected = inspect_source(
        session,
        source_id=source_id,
        request_budget=request_budget,
        execution_key=execution_key,
    )
    allowed = not inspected.missing
    round_key = execution_key or str(source_id)
    return DryRunPlan(
        source_id=str(source_id),
        url=inspected.url,
        method=inspected.method,
        allowed=allowed,
        execution_key=round_key,
        request_budget=request_budget,
        missing=inspected.missing,
    )


def collect_once(
    session: Session,
    *,
    source_id: str | UUID,
    worker_id: str,
    request_budget: int = 1,
    execution_key: str | None = None,
    fetcher: Any,
    max_content_bytes: int = 1_000_000,
    now: datetime | None = None,
) -> CollectResult:
    source_id = _uuid(source_id)
    plan = dry_run(
        session,
        source_id=source_id,
        request_budget=request_budget,
        execution_key=execution_key,
    )
    if fetcher is None:
        raise PocError("synthetic/collection fetcher is required")
    if not plan.allowed:
        raise PocError("source is not ready for collection: " + ", ".join(plan.missing))
    if request_budget < 1:
        raise PocError("request budget must be positive")
    job = create_monitor_job(
        session,
        source_id,
        request_budget=request_budget,
        execution_key=plan.execution_key,
    )
    claimed = JobQueue(session).claim(worker_id, now=now)
    if claimed is None or claimed.id != job.id:
        raise PocError("the source monitor job could not be claimed")
    result = process_collection_job(
        session,
        job.id,
        worker_id,
        fetcher=fetcher,
        max_content_bytes=max_content_bytes,
    )
    return CollectResult(
        job_id=str(job.id),
        status=f"{getattr(result, 'status', '')}",
        version_id=str(result.content_id)
        if getattr(result, "content_id", None)
        else None,
        extraction_job_id=None,
        issues=(),
    )


def inspect_version_ids(session: Session, source_id: UUID) -> tuple[str, str | None]:
    """Return (latest content version id, promoted extraction job id if possible)."""
    row = session.scalar(
        select(models.ContentVersion.id)
        .join(
            models.SourceContent,
            models.ContentVersion.source_content_id == models.SourceContent.id,
        )
        .where(models.SourceContent.source_id == source_id)
        .order_by(models.ContentVersion.version_number.desc())
        .limit(1)
    )
    job = (
        session.scalar(
            select(models.CollectionJob.id)
            .where(models.CollectionJob.idempotency_key == f"extraction:{row}")
            .limit(1)
        )
        if row
        else None
    )
    return (str(row) if row else "", str(job) if job else None)

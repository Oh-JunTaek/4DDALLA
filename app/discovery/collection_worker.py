"""PostgreSQL job -> SourceMonitor -> ContentVersion adapter.

The worker deliberately owns no scheduler. It is a one-step executor for a job
already claimed by ``JobQueue``; the caller decides whether a network transport
is enabled. Tests inject a synthetic ``ContentFetcher`` and never open a
network connection.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.contracts.enums import (
    CollectionPermissionStatus,
    ExecutionStatus,
    PolicyPurpose,
    SourceIdentityStatus,
)
from app.db import models
from app.discovery.source_discovery import url_safety_issue
from app.discovery.source_monitor import (
    ContentFetchRequest,
    FetchedContent,
    SourceMonitor,
    SourceMonitorInput,
    SourceMonitorResult,
    SourceState,
)
from app.discovery.source_registry import resolve_source_purposes
from app.promotion.content import (
    ContentAccessGrant,
    ContentBlock,
    ContentBlockKind,
    ContentEvidence,
    content_digest,
)
from app.promotion.queue import JobQueue
from app.promotion.repository import PostgresContentRepository


def _version_number(session: Session, source_id: UUID) -> int:
    row = session.scalar(
        select(models.ContentVersion.version_number)
        .join(
            models.SourceContent,
            models.ContentVersion.source_content_id == models.SourceContent.id,
        )
        .where(models.SourceContent.source_id == source_id)
        .order_by(models.ContentVersion.version_number.desc())
        .limit(1)
    )
    return int(row or 0) + 1


def _previous_state(session: Session, source_id: UUID) -> SourceState | None:
    checkpoint = session.scalar(
        select(models.SourceCheckpoint)
        .where(models.SourceCheckpoint.source_id == source_id)
        .order_by(
            models.SourceCheckpoint.observed_at.desc(),
            models.SourceCheckpoint.id.desc(),
        )
        .limit(1)
    )
    if checkpoint is None or not checkpoint.content_hash:
        return None
    return SourceState(
        content_hash=checkpoint.content_hash,
        asset_hashes=tuple(checkpoint.asset_hashes or ()),
        observed_at=checkpoint.observed_at,
    )


def _request_budget(payload: Mapping[str, object]) -> int | None:
    raw = payload.get("request_budget", 1)
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 1:
        return None
    return raw

def process_collection_job(
    session: Session,
    job_id: UUID,
    worker_id: str,
    *,
    fetcher: object,
    max_content_bytes: int = 1_000_000,
    monitor: SourceMonitor | None = None,
    now: datetime | None = None,
) -> SourceMonitorResult | None:
    """Execute one claimed collection job with no implicit network access.

    The caller claims the job via ``JobQueue.claim`` first. This function
    validates the lease owner, enforces the source's current permissions, fetches
    once, observes the response, and stores a new immutable content version when
    the monitor reports a change.
    """
    queue = JobQueue(session)
    job = session.get(models.CollectionJob, job_id)
    if job is None or job.status != "RUNNING" or job.lease_owner != worker_id:
        return None
    if job.job_type != "source_monitor":
        queue.fail(job_id, worker_id, "collection.wrong_job_type", retryable=False)
        return None
    if not queue.is_owned(job_id, worker_id, expected_attempt=job.attempt_count):
        return None

    payload = job.payload if isinstance(job.payload, Mapping) else {}
    source_id_value = payload.get("source_id")
    if not source_id_value:
        queue.fail(
            job_id, worker_id, "collection.payload_source_missing", retryable=False
        )
        return None
    try:
        source_id = UUID(str(source_id_value))
    except (TypeError, ValueError):
        queue.fail(
            job_id, worker_id, "collection.payload_source_invalid", retryable=False
        )
        return None

    source = session.get(models.Source, source_id)
    link = session.scalar(
        select(models.SourceLink).where(models.SourceLink.source_id == source_id)
    )
    if source is None or link is None:
        queue.fail(job_id, worker_id, "collection.source_missing", retryable=False)
        return None
    if link.identity_status != SourceIdentityStatus.VERIFIED.value:
        queue.block_for_permission(job_id, worker_id, "collection.identity_unverified")
        return None
    if source.collection_permission != CollectionPermissionStatus.ALLOWED.value:
        queue.block_for_permission(job_id, worker_id, "collection.permission_denied")
        return None

    url = str(payload.get("url") or source.canonical_url)
    method = str(source.permitted_method or "HTML")
    requested_method: object = payload.get("permitted_method")
    if requested_method is not None and str(requested_method) != method:
        queue.fail(job_id, worker_id, "collection.method_mismatch", retryable=False)
        return None
    if url != source.canonical_url or url_safety_issue(url) is not None:
        queue.fail(job_id, worker_id, "collection.url_invalid", retryable=False)
        return None
    if method not in {"HTML", "OFFICIAL_API", "RSS"}:
        queue.fail(job_id, worker_id, "monitor.method_not_allowed", retryable=False)
        return None
    request_budget = _request_budget(payload)
    if request_budget is None:
        queue.fail(
            job_id, worker_id, "collection.request_budget_invalid", retryable=False
        )
        return None

    observation = SourceMonitorInput(
        source_id=source.id,
        store_id=link.store_id,
        brand_id=link.brand_id,
        channel_type=source.channel_type,
        url=url,
        method=method,
        identity_status=SourceIdentityStatus.VERIFIED,
        collection_permission=CollectionPermissionStatus.ALLOWED,
        request_budget=request_budget,
        previous_state=_previous_state(session, source.id),
    )
    current = now or datetime.now(UTC)
    if not queue.is_owned(job_id, worker_id, expected_attempt=job.attempt_count):
        return None
    try:
        response: FetchedContent = fetcher.fetch(
            ContentFetchRequest(
                url=url,
                method=method,
                max_bytes=max_content_bytes,
                request_budget=request_budget,
            )
        )
        engine = monitor or SourceMonitor(  # type: ignore[arg-type]
            fetcher, max_content_bytes=max_content_bytes
        )
        result = engine.observe_response(
            observation,
            response,
            run_id=job_id,
            job_id=job_id,
        )
    except Exception as exc:  # noqa: BLE001 - bounded worker boundary
        error_code = getattr(exc, "error_code", "collection.fetch_failed")
        retryable = bool(getattr(exc, "retryable", False))
        if error_code in {
            "collection.permission_denied",
            "collection.identity_unverified",
        }:
            queue.block_for_permission(job_id, worker_id, error_code)
        else:
            queue.fail(job_id, worker_id, error_code, retryable=retryable)
        return None

    if result is None:
        queue.fail(job_id, worker_id, "collection.monitor_failed", retryable=False)
        return None
    if result.status is ExecutionStatus.RESTRICTED:
        blocked_code = next(
            (
                issue.error_code
                for issue in result.issues
                if "permission" in issue.error_code
            ),
            "collection.permission_denied",
        )
        queue.block_for_permission(job_id, worker_id, blocked_code)
        return result
    if result.status is ExecutionStatus.FAILED:
        retryable = any(issue.retryable for issue in result.issues)
        queue.fail(
            job_id, worker_id, "collection.monitor_failed", retryable=retryable
        )
        return result
    if result.status is ExecutionStatus.UNCHANGED:
        queue.succeed(job_id, worker_id, expected_attempt=job.attempt_count)
        return result

    if not queue.is_owned(job_id, worker_id, expected_attempt=job.attempt_count):
        return result

    # The monitor reports SUCCESS/change; persist an immutable version.
    body = response.body or ""
    if not body.strip():
        queue.fail(job_id, worker_id, "collection.content_missing", retryable=False)
        return result
    granted_purposes = resolve_source_purposes(
        session,
        source.id,
        purposes=tuple(PolicyPurpose),
        at=current,
    )
    if not granted_purposes.get(PolicyPurpose.STORAGE):
        queue.block_for_permission(
            job_id, worker_id, "collection.storage_permission_denied"
        )
        return None
    version_number = _version_number(session, source_id)
    evidence = ContentEvidence(
        content_id=uuid4(),
        version_number=version_number,
        source_id=source.id,
        store_id=link.store_id,
        brand_id=link.brand_id,
        url=source.canonical_url,
        content_hash="pending",
        observed_at=result.observed_at or current,
        blocks=(
            ContentBlock(
                block_id="document",
                kind=ContentBlockKind.HTML
                if "html" in (response.content_type or "").lower()
                else ContentBlockKind.TEXT,
                text=body,
            ),
        ),
        access=ContentAccessGrant(
            identity_status=SourceIdentityStatus.VERIFIED,
            collection_permission=CollectionPermissionStatus.ALLOWED,
            permitted_purposes=tuple(
                purpose
                for purpose in PolicyPurpose
                if granted_purposes.get(purpose, False)
            ),
        ),
    )
    evidence.content_hash = content_digest(evidence)
    evidence.content_id = uuid4()
    version = PostgresContentRepository(session).save_version(
        source_id=source.id,
        url=source.canonical_url,
        content_hash=evidence.content_hash,
        blocks=evidence.blocks,
        observed_at=evidence.observed_at,
        external_content_id=None,
        version_number=version_number,
    )
    evidence.content_id = version.id
    for purpose in PolicyPurpose:
        if not granted_purposes.get(purpose, False):
            continue
        session.add(
            models.ContentAccessEvent(
                content_version_id=version.id,
                purpose=purpose.value,
                identity_status=SourceIdentityStatus.VERIFIED.value,
                collection_permission=CollectionPermissionStatus.ALLOWED.value,
                granted_at=current,
                information_source="source_purpose_grant",
            )
        )
    session.add(
        models.SourceCheckpoint(
            source_id=source.id,
            observed_at=evidence.observed_at,
            change_type=result.change_type.value if result.change_type else None,
            content_hash=evidence.content_hash,
            asset_hashes=sorted(
                {asset.sha256 for asset in response.assets} | set(result.asset_hashes)
            ),
            note="worker persisted content version",
        )
    )
    queue.enqueue(
        job_type="promotion.extract",
        idempotency_key=f"extraction:{version.id}",
        payload={
            "content_version_id": str(version.id),
            "source_id": str(source.id),
            "source_content_external_id": None,
        },
    )
    queue.succeed(job_id, worker_id, expected_attempt=job.attempt_count)
    return result

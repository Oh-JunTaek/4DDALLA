"""One-step execution engine for ``promotion.extract`` jobs.

The caller supplies the extraction engine (and optional validator) so local-model
selection and policy stay outside this storage adapter. The worker never
publishes anything; it records extraction evidence and, when a validator is
provided, creates an immutable candidate revision for later review.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.contracts.enums import ExecutionStatus, PolicyPurpose
from app.db import models
from app.discovery.providers import ProviderExecutionError
from app.promotion.extraction import PromotionExtractionResult, PromotionExtractor
from app.promotion.queue import JobQueue
from app.promotion.repository import (
    PostgresContentRepository,
    PromotionPersistence,
)
from app.promotion.validation import PromotionValidator


def process_extraction_job(
    session: Session,
    job_id: UUID,
    worker_id: str,
    *,
    extractor: PromotionExtractor,
    validator: PromotionValidator | None = None,
    now: datetime | None = None,
) -> PromotionExtractionResult | None:
    """Execute one claimed extraction job and persist its evidence.

    The extraction run's unique key makes repeated deliveries idempotent.  A zero
    candidate result is still a successful investigation; it is never blanked
    into a failure.  Validator output is stored as a candidate revision but is
    never promoted to public state.
    """
    queue = JobQueue(session)
    job = session.get(models.CollectionJob, job_id)
    if job is None or job.status != "RUNNING" or job.lease_owner != worker_id:
        return None
    if job.job_type != "promotion.extract":
        queue.fail(
            job_id,
            worker_id,
            "promotion.wrong_job_type",
            retryable=False,
        )
        return None
    if not queue.is_owned(job_id, worker_id, expected_attempt=job.attempt_count):
        return None

    payload = job.payload if isinstance(job.payload, Mapping) else {}
    content_version_id_value = payload.get("content_version_id")
    if not content_version_id_value:
        queue.fail(
            job_id,
            worker_id,
            "promotion.payload_missing_content_version",
            retryable=False,
        )
        return None
    try:
        content_version_id = UUID(str(content_version_id_value))
    except (TypeError, ValueError):
        queue.fail(
            job_id,
            worker_id,
            "promotion.payload_invalid_content_version",
            retryable=False,
        )
        return None

    evidence = PostgresContentRepository(session).get(content_version_id)
    if evidence is None:
        queue.fail(job_id, worker_id, "promotion.content_missing", retryable=False)
        return None

    current = now or datetime.now(UTC)
    if not queue.is_owned(
        job_id,
        worker_id,
        expected_attempt=job.attempt_count,
        now=current,
    ):
        return None

    try:
        result = extractor.execute(
            content_version_id,
            run_id=job_id,
            job_id=job_id,
        )
    except ProviderExecutionError as exc:
        queue.fail(
            job_id,
            worker_id,
            f"promotion.provider_{exc.error_code}",
            retryable=exc.retryable,
            expected_attempt=job.attempt_count,
        )
        return None

    # The lease may have expired while the model was running; never persist an
    # output after the worker lost ownership of the job.
    if not queue.is_owned(job_id, worker_id, expected_attempt=job.attempt_count):
        return None

    # Re-check the latest purpose decision rather than the snapshot embedded in
    # the content version.  A revocation made while the model was running must
    # prevent both storage and any later publication.
    latest_grant = session.scalar(
        select(models.SourceAccessGrant)
        .where(
            models.SourceAccessGrant.source_id == evidence.source_id,
            models.SourceAccessGrant.purpose == PolicyPurpose.PROCESSING.value,
            models.SourceAccessGrant.decided_at <= datetime.now(UTC),
        )
        .order_by(
            models.SourceAccessGrant.decided_at.desc(),
            models.SourceAccessGrant.id.desc(),
        )
    )
    if latest_grant is None or not latest_grant.allowed:
        queue.fail(
            job_id,
            worker_id,
            "policy.processing_permission_revoked",
            retryable=False,
            expected_attempt=job.attempt_count,
        )
        return None

    persistence = PromotionPersistence(session)
    try:
        persistence.record_extraction(
            result,
            content_version_id=content_version_id,
            replace_failed=result.execution_status is ExecutionStatus.SUCCESS,
        )
        if validator is not None and result.execution_status is ExecutionStatus.SUCCESS:
            for candidate in result.candidates:
                validation = validator.validate(
                    candidate,
                    evidence,
                    ocr_results=result.ocr_results,
                )
                persistence.create_promotion_revision(
                    candidate,
                    validation,
                    content_version_id=content_version_id,
                )
    except Exception:  # noqa: BLE001 - never leave a half-committed success pending
        queue.fail(
            job_id,
            worker_id,
            "policy.persistence_failed",
            retryable=False,
            expected_attempt=job.attempt_count,
        )
        return None

    if result.execution_status is ExecutionStatus.RESTRICTED:
        queue.block_for_permission(
            job_id,
            worker_id,
            "policy.permission_required",
            expected_attempt=job.attempt_count,
        )
        return result
    if result.execution_status is ExecutionStatus.FAILED:
        queue.fail(
            job_id,
            worker_id,
            "policy.extraction_failed",
            retryable=False,
            expected_attempt=job.attempt_count,
        )
        return result
    queue.succeed(
        job_id,
        worker_id,
        expected_attempt=job.attempt_count,
    )
    return result

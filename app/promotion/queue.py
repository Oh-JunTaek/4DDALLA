"""PostgreSQL-backed extraction/processing job queue.

The queue is intentionally small: no Redis, no Celery, no external scheduler.
A short transaction claims one job with ``SELECT ... FOR UPDATE SKIP LOCKED``;
a finite lease can be reclaimed after a crashed worker.  The caller commits the
transaction after handing the job to its processor.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db import models


@dataclass(frozen=True, slots=True)
class ClaimedJob:
    id: UUID
    job_type: str
    payload: dict[str, Any]
    attempt: int
    idempotency_key: str


def _aware(value: datetime | None) -> datetime:
    current = value or datetime.now(UTC)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("time must be timezone-aware")
    return current


class JobQueue:
    """Minimal PostgreSQL-backed work queue with no external infrastructure."""

    def __init__(
        self,
        session: Session,
        *,
        lease_seconds: int = 120,
        retry_delay_seconds: int = 30,
        max_attempts: int = 5,
    ) -> None:
        if lease_seconds <= 0 or retry_delay_seconds <= 0 or max_attempts <= 0:
            raise ValueError("queue timing and attempt limits must be positive")
        self._session = session
        self._lease_seconds = lease_seconds
        self._retry_delay_seconds = retry_delay_seconds
        self._max_attempts = max_attempts

    def enqueue(
        self,
        *,
        job_type: str,
        idempotency_key: str,
        payload: dict[str, Any],
        available_at: datetime | None = None,
    ) -> models.CollectionJob:
        if not job_type.strip() or not idempotency_key.strip() or not payload:
            raise ValueError("job type, idempotency key and payload are required")
        existing = self._session.scalar(
            select(models.CollectionJob).where(
                models.CollectionJob.job_type == job_type,
                models.CollectionJob.idempotency_key == idempotency_key,
            )
        )
        if existing is not None:
            return existing
        job = models.CollectionJob(
            id=uuid4(),
            job_type=job_type,
            status="PENDING",
            payload=payload,
            idempotency_key=idempotency_key,
            available_at=_aware(available_at),
        )
        self._session.add(job)
        self._session.flush()
        return job

    def claim(
        self,
        worker_id: str,
        *,
        job_id: UUID | None = None,
        now: datetime | None = None,
    ) -> ClaimedJob | None:
        current = _aware(now)
        statement = (
            select(models.CollectionJob)
            .where(
                models.CollectionJob.available_at <= current,
                or_(
                    models.CollectionJob.status.in_(("PENDING", "RETRY_WAIT")),
                    (
                        models.CollectionJob.status == "RUNNING"
                        and models.CollectionJob.lease_expires_at.is_not(None)
                        and models.CollectionJob.lease_expires_at <= current
                    ),
                ),
                models.CollectionJob.attempt_count < self._max_attempts,
                or_(
                    models.CollectionJob.next_attempt_at.is_(None),
                    models.CollectionJob.next_attempt_at <= current,
                ),
            )
            .order_by(models.CollectionJob.available_at)
            .with_for_update(skip_locked=True)
        )
        if job_id is not None:
            statement = statement.where(models.CollectionJob.id == job_id)
        job = self._session.scalar(statement)
        if job is None:
            return None
        job.status = "RUNNING"
        job.lease_owner = worker_id
        job.lease_expires_at = current + timedelta(seconds=self._lease_seconds)
        job.attempt_count += 1
        job.next_attempt_at = None
        job.last_error_code = None
        self._session.flush()
        self._session.add(
            models.CollectionAttempt(
                id=uuid4(),
                job_id=job.id,
                attempt_number=job.attempt_count,
                lease_owner=worker_id,
                started_at=current,
                status="RUNNING",
            )
        )
        self._session.flush()
        return ClaimedJob(
            id=job.id,
            job_type=job.job_type,
            payload=dict(job.payload),
            attempt=job.attempt_count,
            idempotency_key=job.idempotency_key,
        )

    def succeed(
        self,
        job_id: UUID,
        worker_id: str,
        *,
        expected_attempt: int | None = None,
    ) -> None:
        job = self._session.get(models.CollectionJob, job_id)
        if not self._owns(job, worker_id, expected_attempt):
            return
        self._finish(job, "SUCCEEDED", None)

    def fail(
        self,
        job_id: UUID,
        worker_id: str,
        error_code: str,
        *,
        retryable: bool,
        expected_attempt: int | None = None,
    ) -> None:
        job = self._session.get(models.CollectionJob, job_id)
        if not self._owns(job, worker_id, expected_attempt):
            return
        if retryable and job.attempt_count < self._max_attempts:
            self._finish(job, "RETRY_WAIT", error_code)
            job.next_attempt_at = _aware(None) + timedelta(
                seconds=self._retry_delay_seconds
            )
            self._session.flush()
            return
        self._finish(job, "FAILED", error_code)

    def block_for_permission(
        self,
        job_id: UUID,
        worker_id: str,
        error_code: str,
        *,
        expected_attempt: int | None = None,
    ) -> None:
        job = self._session.get(models.CollectionJob, job_id)
        if not self._owns(job, worker_id, expected_attempt):
            return
        self._finish(job, "PERMISSION_BLOCKED", error_code)

    def is_owned(
        self,
        job_id: UUID,
        worker_id: str,
        *,
        expected_attempt: int | None = None,
        now: datetime | None = None,
    ) -> bool:
        """Whether *worker_id* currently holds a valid, unexpired lease."""
        return self._owns(
            self._session.get(models.CollectionJob, job_id),
            worker_id,
            expected_attempt,
            now=now,
        )

    def renew_lease(
        self,
        job_id: UUID,
        worker_id: str,
        *,
        lease_seconds: int | None = None,
        expected_attempt: int | None = None,
        now: datetime | None = None,
    ) -> datetime | None:
        """Extend an unexpired lease; returns the new expiry or None."""
        job = self._session.get(models.CollectionJob, job_id)
        if not self._owns(job, worker_id, expected_attempt, now=now):
            return None
        seconds = lease_seconds if lease_seconds is not None else self._lease_seconds
        if isinstance(seconds, bool) or not isinstance(seconds, int) or seconds <= 0:
            raise ValueError("lease_seconds must be a positive int")
        job.lease_expires_at = _aware(now) + timedelta(seconds=seconds)
        self._session.flush()
        return job.lease_expires_at

    def _owns(
        self,
        job: models.CollectionJob | None,
        worker_id: str,
        expected_attempt: int | None = None,
        *,
        now: datetime | None = None,
    ) -> bool:
        if job is None or job.status != "RUNNING" or job.lease_owner != worker_id:
            return False
        if expected_attempt is not None and expected_attempt != job.attempt_count:
            return False
        current = _aware(now)
        lease = job.lease_expires_at
        if lease is None or lease.tzinfo is None or lease.utcoffset() is None:
            return False
        return not lease <= current

    def _finish(
        self, job: models.CollectionJob, status: str, error_code: str | None
    ) -> None:
        job.status = status
        job.lease_owner = None
        label = {
            "SUCCESS": "SUCCESS",
            "SUCCEEDED": "SUCCESS",
            "RETRY_WAIT": "RETRY_WAIT",
            "FAILED": "FAILED",
            "PERMISSION_BLOCKED": "PERMISSION_BLOCKED",
        }.get(status, status)
        job.last_error_code = error_code
        job.lease_expires_at = None
        attempt = self._session.scalar(
            select(models.CollectionAttempt)
            .where(models.CollectionAttempt.job_id == job.id)
            .order_by(models.CollectionAttempt.attempt_number.desc())
            .limit(1)
        )
        if attempt is not None:
            attempt.status = label
            attempt.finished_at = _aware(None)
            attempt.error_code = error_code
        self._session.flush()

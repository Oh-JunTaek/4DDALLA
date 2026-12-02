"""SQLAlchemy models for content, extraction, queue and publication persistence.

These tables are added by Alembic revisions 006 and 007.  They mirror the
logical entities in ``Docs/DATA_MODEL.md`` and extend the applied domain layer in
``app.db.models``; importing this module registers them on ``Base.metadata``.
"""

from __future__ import annotations

import datetime
import uuid

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


def _uuid4() -> uuid.UUID:
    return uuid.uuid4()


class SourceContent(Base):
    __tablename__ = "source_contents"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("sources.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    external_content_id: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    canonical_url: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.func.now(),
        onupdate=sa.func.now(),
    )

    __table_args__ = (
        sa.UniqueConstraint(
            "source_id",
            "external_content_id",
            name="uq_source_contents_source_external",
        ),
        sa.CheckConstraint(
            "external_content_id IS NULL OR external_content_id <> ''",
            name="ck_source_contents_external_id_nonblank",
        ),
    )


class ContentVersion(Base):
    __tablename__ = "content_versions"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    source_content_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("source_contents.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    version_number: Mapped[int] = mapped_column(sa.Integer(), nullable=False)
    content_hash: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    asset_hash: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    observed_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False
    )
    created_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.func.now(),
        onupdate=sa.func.now(),
    )

    __table_args__ = (
        sa.UniqueConstraint(
            "source_content_id",
            "version_number",
            name="uq_content_versions_source_version",
        ),
        sa.CheckConstraint(
            "length(content_hash) = 64 AND content_hash = lower(content_hash)",
            name="ck_content_versions_hash_lower_hex",
        ),
        sa.CheckConstraint("version_number >= 1", name="ck_content_versions_positive"),
    )


class ContentBlock(Base):
    __tablename__ = "content_blocks"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    content_version_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("content_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    block_id: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    block_kind: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    ordinal: Mapped[int] = mapped_column(sa.Integer(), nullable=False)
    block_text: Mapped[str] = mapped_column(sa.Text(), nullable=False)

    __table_args__ = (
        sa.UniqueConstraint(
            "content_version_id",
            "ordinal",
            name="uq_content_blocks_version_ordinal",
        ),
        sa.UniqueConstraint(
            "content_version_id",
            "block_id",
            name="uq_content_blocks_version_block_id",
        ),
        sa.CheckConstraint(
            "block_kind IN ('html','text')", name="ck_content_blocks_kind"
        ),
        sa.CheckConstraint("ordinal >= 0", name="ck_content_blocks_ordinal"),
        sa.CheckConstraint(
            "block_id <> ''", name="ck_content_blocks_block_id_nonblank"
        ),
    )


class ContentAsset(Base):
    __tablename__ = "content_assets"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    content_version_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("content_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sha256: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    content_type: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    byte_length: Mapped[int | None] = mapped_column(sa.Integer(), nullable=True)
    width: Mapped[int | None] = mapped_column(sa.Integer(), nullable=True)
    height: Mapped[int | None] = mapped_column(sa.Integer(), nullable=True)
    external_reference: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)

    __table_args__ = (
        sa.UniqueConstraint(
            "content_version_id",
            "sha256",
            name="uq_content_assets_version_digest",
        ),
        sa.CheckConstraint(
            "length(sha256) = 64 AND sha256 = lower(sha256)",
            name="ck_content_assets_hash_lower_hex",
        ),
        sa.CheckConstraint(
            "byte_length IS NULL OR byte_length >= 0",
            name="ck_content_assets_byte_length",
        ),
        sa.CheckConstraint(
            "width IS NULL OR width >= 1", name="ck_content_assets_width"
        ),
        sa.CheckConstraint(
            "height IS NULL OR height >= 1", name="ck_content_assets_height"
        ),
    )


class ContentAccessEvent(Base):
    __tablename__ = "content_access_events"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    content_version_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("content_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    purpose: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    identity_status: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    collection_permission: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    policy_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("data_usage_policies.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    policy_version: Mapped[int | None] = mapped_column(sa.Integer(), nullable=True)
    granted_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False
    )
    revoked_at: Mapped[datetime.datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True
    )
    information_source: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)

    __table_args__ = (
        sa.CheckConstraint(
            "purpose IN ('COLLECTION','STORAGE','PROCESSING','INTERNAL_ANALYSIS',"
            "'SERVICE_DISPLAY','EXTERNAL_AI_TRANSFER','REDISTRIBUTION',"
            "'COMMERCIAL_USE')",
            name="ck_content_access_event_purpose",
        ),
        sa.CheckConstraint(
            "identity_status IS NULL OR identity_status IN "
            "('VERIFIED','REVIEW_REQUIRED','REJECTED')",
            name="ck_content_access_event_identity",
        ),
        sa.CheckConstraint(
            "collection_permission IS NULL OR collection_permission IN "
            "('ALLOWED','RESTRICTED','UNKNOWN')",
            name="ck_content_access_event_collection_permission",
        ),
        sa.CheckConstraint(
            "revoked_at IS NULL OR revoked_at >= granted_at",
            name="ck_content_access_event_valid_window",
        ),
        sa.CheckConstraint(
            "policy_version IS NULL OR policy_version >= 1",
            name="ck_content_access_event_policy_version",
        ),
        sa.Index(
            "ix_content_access_events_version_purpose",
            "content_version_id",
            "purpose",
        ),
    )


class ExtractionRun(Base):
    __tablename__ = "extraction_runs"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    input_content_version_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("content_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    content_hash: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    extractor_version: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    schema_version: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    model_id: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    model_version: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    execution_status: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    candidate_fingerprint: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    classification: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    started_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False
    )
    finished_at: Mapped[datetime.datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True
    )
    error_code: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)

    __table_args__ = (
        sa.UniqueConstraint(
            "input_content_version_id",
            "content_hash",
            "extractor_version",
            "schema_version",
            "model_id",
            "model_version",
            name="uq_extraction_runs_idempotency",
        ),
        sa.CheckConstraint(
            "execution_status IN ('SUCCESS','PARTIAL','FAILED','RESTRICTED',"
            "'UNCHANGED')",
            name="ck_extraction_runs_status",
        ),
        sa.CheckConstraint(
            "finished_at IS NULL OR finished_at >= started_at",
            name="ck_extraction_runs_time_range",
        ),
        sa.CheckConstraint(
            "length(content_hash) = 64 AND content_hash = lower(content_hash)",
            name="ck_extraction_runs_hash_lower_hex",
        ),
    )


class ExtractionCandidate(Base):
    __tablename__ = "extraction_candidates"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("extraction_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    position: Mapped[int] = mapped_column(sa.Integer(), nullable=False)
    candidate_fingerprint: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    payload: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        sa.UniqueConstraint(
            "run_id", "position", name="uq_extraction_candidates_run_position"
        ),
        sa.CheckConstraint("position >= 0", name="ck_extraction_candidates_position"),
        sa.CheckConstraint(
            "length(candidate_fingerprint) = 64",
            name="ck_extraction_candidates_fingerprint_length",
        ),
    )


class SourceCheckpoint(Base):
    __tablename__ = "source_checkpoints"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("sources.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    observed_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False
    )
    change_type: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    content_hash: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    asset_hashes: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")
    )
    etag: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    last_modified: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    note: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)

    __table_args__ = (
        sa.CheckConstraint(
            "change_type IS NULL OR change_type IN "
            "('NEW','UPDATED','ASSET_UPDATED','MISSING_FROM_LIST','UNAVAILABLE')",
            name="ck_source_checkpoints_change_type",
        ),
    )


class CollectionJob(Base):
    __tablename__ = "collection_jobs"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    job_type: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    status: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    payload: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    available_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False
    )
    lease_owner: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    lease_expires_at: Mapped[datetime.datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True
    )
    attempt_count: Mapped[int] = mapped_column(sa.Integer(), nullable=False, default=0)
    next_attempt_at: Mapped[datetime.datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True
    )
    last_error_code: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )

    __table_args__ = (
        sa.UniqueConstraint(
            "job_type", "idempotency_key", name="uq_collection_jobs_type_key"
        ),
        sa.CheckConstraint(
            "status IN ('PENDING','RUNNING','SUCCEEDED','FAILED',"
            "'RETRY_WAIT','PERMISSION_BLOCKED')",
            name="ck_collection_jobs_status",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0", name="ck_collection_jobs_attempt_count"
        ),
        sa.CheckConstraint("job_type <> ''", name="ck_collection_jobs_type_nonblank"),
        sa.CheckConstraint(
            "idempotency_key <> ''",
            name="ck_collection_jobs_idempotency_key_nonblank",
        ),
    )


class CollectionAttempt(Base):
    __tablename__ = "collection_attempts"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("collection_jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    attempt_number: Mapped[int] = mapped_column(sa.Integer(), nullable=False)
    lease_owner: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    started_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False
    )
    finished_at: Mapped[datetime.datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True
    )
    status: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    error_code: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)

    __table_args__ = (
        sa.UniqueConstraint(
            "job_id", "attempt_number", name="uq_collection_attempts_job_attempt"
        ),
        sa.CheckConstraint("attempt_number >= 1", name="ck_collection_attempts_number"),
        sa.CheckConstraint(
            "status IN ('RUNNING','SUCCESS','FAILED','RETRY_WAIT','PERMISSION_BLOCKED')",
            name="ck_collection_attempts_status",
        ),
        sa.CheckConstraint(
            "finished_at IS NULL OR finished_at >= started_at",
            name="ck_collection_attempts_time_range",
        ),
    )


class ErrorEvent(Base):
    """One occurred failure; the table is for aggregation, not a lost counter."""

    __tablename__ = "error_events"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("collection_jobs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), nullable=True, index=True
    )
    module: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    error_code: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    severity: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    occurred_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False
    )
    retryable: Mapped[bool] = mapped_column(sa.Boolean(), nullable=False)
    fingerprint: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    redacted_context: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        sa.CheckConstraint(
            "severity IN ('CRITICAL','HIGH','MEDIUM','LOW')",
            name="ck_error_events_severity",
        ),
        sa.CheckConstraint(
            "module <> '' AND error_code <> ''", name="ck_error_events_identity"
        ),
        sa.Index("ix_error_events_occurred_at", "occurred_at"),
    )

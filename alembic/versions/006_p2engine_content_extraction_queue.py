"""P2-ENGINE content/extraction/queue tables (006).

Additive revision: source content and immutable version archives, normalized
text blocks, asset references, access-audit rows, extraction run receipts, a
checkpoint table, and the PostgreSQL-backed collection queue.  None of these
tables stores decoded image bytes or OpenAI/LLM prompts; extraction payloads
remain schema-versioned JSONB.

Revision 001-005 are intentionally untouched.
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID

from alembic import op

revision = "006"
down_revision = "005"
branch_labels = None
depends_on = None

_UTC = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "source_contents",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column(
            "source_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("sources.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("external_content_id", sa.Text(), nullable=True),
        sa.Column("canonical_url", sa.Text(), nullable=False),
        sa.Column("created_at", _UTC, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", _UTC, nullable=False, server_default=sa.func.now()),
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
    op.create_index("ix_source_contents_source_id", "source_contents", ["source_id"])
    op.create_index(
        "ix_source_contents_external_id", "source_contents", ["external_content_id"]
    )

    op.create_table(
        "content_versions",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column(
            "source_content_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("source_contents.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.Text(), nullable=False),
        sa.Column("asset_hash", sa.Text(), nullable=True),
        sa.Column("observed_at", _UTC, nullable=False),
        sa.Column("created_at", _UTC, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", _UTC, nullable=False, server_default=sa.func.now()),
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
    op.create_index(
        "ix_content_versions_source_content_id",
        "content_versions",
        ["source_content_id"],
    )

    op.create_table(
        "content_blocks",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column(
            "content_version_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("content_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("block_id", sa.Text(), nullable=False),
        sa.Column("block_kind", sa.Text(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("block_text", sa.Text(), nullable=False),
        sa.UniqueConstraint(
            "content_version_id", "ordinal", name="uq_content_blocks_version_ordinal"
        ),
        sa.UniqueConstraint(
            "content_version_id", "block_id", name="uq_content_blocks_version_block_id"
        ),
        sa.CheckConstraint(
            "block_kind IN ('html','text')", name="ck_content_blocks_kind"
        ),
        sa.CheckConstraint("ordinal >= 0", name="ck_content_blocks_ordinal"),
        sa.CheckConstraint(
            "block_id <> ''", name="ck_content_blocks_block_id_nonblank"
        ),
    )
    op.create_index(
        "ix_content_blocks_version_id", "content_blocks", ["content_version_id"]
    )

    op.create_table(
        "content_assets",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column(
            "content_version_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("content_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("content_type", sa.Text(), nullable=True),
        sa.Column("byte_length", sa.Integer(), nullable=True),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("external_reference", sa.Text(), nullable=True),
        sa.UniqueConstraint(
            "content_version_id", "sha256", name="uq_content_assets_version_digest"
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
    op.create_index(
        "ix_content_assets_version_id", "content_assets", ["content_version_id"]
    )

    op.create_table(
        "content_access_events",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column(
            "content_version_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("content_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("identity_status", sa.Text(), nullable=True),
        sa.Column("collection_permission", sa.Text(), nullable=True),
        sa.Column(
            "policy_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("data_usage_policies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("policy_version", sa.Integer(), nullable=True),
        sa.Column("granted_at", _UTC, nullable=False),
        sa.Column("revoked_at", _UTC, nullable=True),
        sa.Column("information_source", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "purpose IN ('COLLECTION','STORAGE','PROCESSING','INTERNAL_ANALYSIS','SERVICE_DISPLAY','EXTERNAL_AI_TRANSFER','REDISTRIBUTION','COMMERCIAL_USE')",
            name="ck_content_access_event_purpose",
        ),
        sa.CheckConstraint(
            "identity_status IS NULL OR identity_status IN ('VERIFIED','REVIEW_REQUIRED','REJECTED')",
            name="ck_content_access_event_identity",
        ),
        sa.CheckConstraint(
            "collection_permission IS NULL OR collection_permission IN ('ALLOWED','RESTRICTED','UNKNOWN')",
            name="ck_content_access_event_collection_permission",
        ),
    )
    op.create_table(
        "extraction_runs",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column(
            "input_content_version_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("content_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("content_hash", sa.Text(), nullable=False),
        sa.Column("extractor_version", sa.Text(), nullable=False),
        sa.Column("schema_version", sa.Text(), nullable=False),
        sa.Column("model_id", sa.Text(), nullable=False),
        sa.Column("model_version", sa.Text(), nullable=False),
        sa.Column("execution_status", sa.Text(), nullable=False),
        sa.Column("candidate_fingerprint", sa.Text(), nullable=True),
        sa.Column("classification", sa.Text(), nullable=True),
        sa.Column("started_at", _UTC, nullable=False),
        sa.Column("finished_at", _UTC, nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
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
            "execution_status IN ('SUCCESS','PARTIAL','FAILED','RESTRICTED','UNCHANGED')",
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

    op.create_table(
        "extraction_candidates",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column(
            "run_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("extraction_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("candidate_fingerprint", sa.Text(), nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        sa.UniqueConstraint(
            "run_id", "position", name="uq_extraction_candidates_run_position"
        ),
        sa.CheckConstraint("position >= 0", name="ck_extraction_candidates_position"),
        sa.CheckConstraint(
            "length(candidate_fingerprint) = 64",
            name="ck_extraction_candidates_fingerprint_length",
        ),
    )
    op.create_index(
        "ix_extraction_candidates_run_id", "extraction_candidates", ["run_id"]
    )

    op.create_table(
        "source_checkpoints",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column(
            "source_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("sources.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("observed_at", _UTC, nullable=False),
        sa.Column("change_type", sa.Text(), nullable=True),
        sa.Column("content_hash", sa.Text(), nullable=True),
        sa.Column("etag", sa.Text(), nullable=True),
        sa.Column("last_modified", sa.Text(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "change_type IS NULL OR change_type IN ('NEW','UPDATED','ASSET_UPDATED','MISSING_FROM_LIST','UNAVAILABLE')",
            name="ck_source_checkpoints_change_type",
        ),
    )
    op.create_index(
        "ix_source_checkpoints_source_id", "source_checkpoints", ["source_id"]
    )

    op.create_table(
        "collection_jobs",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column("job_type", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("available_at", _UTC, nullable=False),
        sa.Column("lease_owner", sa.Text(), nullable=True),
        sa.Column("lease_expires_at", _UTC, nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_attempt_at", _UTC, nullable=True),
        sa.Column("last_error_code", sa.Text(), nullable=True),
        sa.Column("created_at", _UTC, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", _UTC, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint(
            "job_type", "idempotency_key", name="uq_collection_jobs_type_key"
        ),
        sa.CheckConstraint(
            "status IN ('PENDING','RUNNING','SUCCEEDED','FAILED','RETRY_WAIT','PERMISSION_BLOCKED')",
            name="ck_collection_jobs_status",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0", name="ck_collection_jobs_attempt_count"
        ),
        sa.CheckConstraint("job_type <> ''", name="ck_collection_jobs_type_nonblank"),
        sa.CheckConstraint(
            "idempotency_key <> ''", name="ck_collection_jobs_idempotency_key_nonblank"
        ),
    )
    op.create_index(
        "ix_collection_jobs_status_available",
        "collection_jobs",
        ["status", "available_at"],
    )

    op.create_table(
        "collection_attempts",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column(
            "job_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("collection_jobs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("lease_owner", sa.Text(), nullable=True),
        sa.Column("started_at", _UTC, nullable=False),
        sa.Column("finished_at", _UTC, nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("error_code", sa.Text(), nullable=True),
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
    op.create_index("ix_collection_attempts_job_id", "collection_attempts", ["job_id"])

    op.create_table(
        "error_events",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column(
            "job_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("collection_jobs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("run_id", PGUUID(as_uuid=True), nullable=True),
        sa.Column("module", sa.Text(), nullable=False),
        sa.Column("error_code", sa.Text(), nullable=False),
        sa.Column("severity", sa.Text(), nullable=False),
        sa.Column("occurred_at", _UTC, nullable=False),
        sa.Column("retryable", sa.Boolean(), nullable=False),
        sa.Column("fingerprint", sa.Text(), nullable=False),
        sa.Column("redacted_context", JSONB, nullable=False),
        sa.CheckConstraint(
            "severity IN ('CRITICAL','HIGH','MEDIUM','LOW')",
            name="ck_error_events_severity",
        ),
        sa.CheckConstraint(
            "module <> '' AND error_code <> ''", name="ck_error_events_identity"
        ),
    )
    op.create_index("ix_error_events_occurred_at", "error_events", ["occurred_at"])


def downgrade() -> None:
    op.drop_table("error_events")
    op.drop_table("collection_attempts")
    op.drop_table("collection_jobs")
    op.drop_table("source_checkpoints")
    op.drop_table("extraction_candidates")
    op.drop_table("extraction_runs")
    op.drop_table("content_access_events")
    op.drop_table("content_assets")
    op.drop_table("content_blocks")
    op.drop_table("content_versions")
    op.drop_table("source_contents")

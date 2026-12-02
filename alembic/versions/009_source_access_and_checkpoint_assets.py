"""Add source purpose decisions and checkpoint asset hashes (009, additive).

Source classification must not be confused with purpose-specific permission.
This revision records review decisions for CONTENT-GRANT purposes on the source
itself, and retains asset fingerprints alongside the latest checkpoint so a
repeated fetch can be compared without re-obtaining image bytes.
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID

from alembic import op

revision = "009"
down_revision = "008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "source_checkpoints",
        sa.Column(
            "asset_hashes",
            JSONB,
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.create_table(
        "source_access_grants",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column(
            "source_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("sources.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("allowed", sa.Boolean(), nullable=False),
        sa.Column("scope", sa.Text(), nullable=True),
        sa.Column("evidence_ref", sa.Text(), nullable=True),
        sa.Column("decided_by", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "purpose IN ('COLLECTION','STORAGE','PROCESSING','INTERNAL_ANALYSIS',"
            "'SERVICE_DISPLAY','EXTERNAL_AI_TRANSFER','REDISTRIBUTION',"
            "'COMMERCIAL_USE')",
            name="ck_source_access_grants_purpose",
        ),
    )
    op.create_index(
        "ix_source_access_grants_source_id",
        "source_access_grants",
        ["source_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_source_access_grants_source_id", table_name="source_access_grants"
    )
    op.drop_table("source_access_grants")
    op.drop_column("source_checkpoints", "asset_hashes")

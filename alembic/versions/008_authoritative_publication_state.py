"""Add authoritative publication state and current-record uniqueness (008, additive).

Revision 007 stored publication snapshots but did not retain the store-side
state needed to re-evaluate them at read time.  A projection can become stale
when a store closes, an emergency block is raised, display permission expires,
a newer revision supersedes the published one, or the event is cancelled.

This revision adds:

- ``promotions.cancelled_at`` — an explicit cancellation timestamp for events
  that were previously published/confirmed;
- ``store_display_state`` — one current rights/operational anchor per store
  (operational state, emergency block, display permission and expiry,
  revalidation-required);
- a partial unique index that makes at most one current publication record
  (``retired_at IS NULL``) exist for a ``(store_id, promotion_id)`` pair.

All changes are additive.  Existing rows remain valid; a missing display-state
row is treated as unknown by the read path and therefore blocks publication
rather than being assumed permissive.
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID as PGUUID

from alembic import op

revision = "008"
down_revision = "007"
branch_labels = None
depends_on = None

_UTC = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.add_column("promotions", sa.Column("cancelled_at", _UTC, nullable=True))

    op.create_table(
        "store_display_state",
        sa.Column(
            "store_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("stores.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "operational_state",
            sa.Text(),
            nullable=False,
            server_default="UNKNOWN",
        ),
        sa.Column(
            "emergency_blocked",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column(
            "display_permission",
            sa.Text(),
            nullable=False,
            server_default="NOT_GRANTED",
        ),
        sa.Column("display_permission_expires_at", _UTC, nullable=True),
        sa.Column(
            "revalidation_required",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column(
            "updated_at",
            _UTC,
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "operational_state IN ('OPEN','CLOSED','UNKNOWN')",
            name="ck_store_display_state_operational",
        ),
        sa.CheckConstraint(
            "display_permission IN ('GRANTED','NOT_GRANTED','REVOKED')",
            name="ck_store_display_state_display_permission",
        ),
    )

    op.create_index(
        "uq_publication_records_current_store_promotion",
        "publication_records",
        ["store_id", "promotion_id"],
        unique=True,
        postgresql_where=sa.text("retired_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_publication_records_current_store_promotion",
        table_name="publication_records",
    )
    op.drop_table("store_display_state")
    op.drop_column("promotions", "cancelled_at")

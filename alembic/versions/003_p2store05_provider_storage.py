"""P2-STORE-05: place-provider registry and observation storage foundation.

Adds the place-data governance/storage base that the 공단 adapter and the store
repository build on: provider registry (``data_providers``), versioned,
evidence-bearing usage policies with per-purpose decisions
(``data_usage_policies`` + ``data_usage_policy_purposes``), external-place
references (``provider_place_refs``) and batch-scoped observations
(``place_observations``).

- Additive only: nothing is dropped and existing data is untouched. Upgrade and
  downgrade of the released chain (001 -> 002 -> 003) are schema operations; a
  downgrade does NOT restore dropped rows (standard Alembic schema-restoration
  semantics, matching revision 002's stated policy).
- No PostGIS column is introduced here (the ``stores.location`` geography
  lives in 002); UUID PKs and TIMESTAMPTZ follow the existing convention.
- No secrets/keys are stored: URLs are policy *evidence references* only.
- Physical column/nullability/CHECK/UNIQUE/index choices match the ORM
  (``app/db/models.py``) and remain subject to the storage design
  documented in ``Docs/P2-STORE-05-physical-model.md``.
- Revision 001 and 002 are intentionally not modified.
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID as PGUUID

from alembic import op

revision = "003"
down_revision = "002"
branch_labels = None
depends_on = None

_UTC = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "data_providers",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column("provider_code", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("endpoint_base", sa.Text(), nullable=True),
        sa.Column("contract_version", sa.Text(), nullable=True),
        sa.Column("docs_checked_at", _UTC, nullable=True),
        sa.Column("created_at", _UTC, nullable=False, server_default=sa.func.now()),
        sa.Column(
            "updated_at",
            _UTC,
            nullable=False,
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE','INACTIVE','RETIRED')",
            name="ck_data_providers_status",
        ),
    )
    op.create_index(
        "ix_data_providers_provider_code", "data_providers", ["provider_code"]
    )
    op.create_index("ix_data_providers_status", "data_providers", ["status"])

    op.create_table(
        "data_usage_policies",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column(
            "provider_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("data_providers.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("dataset_identifier", sa.Text(), nullable=True),
        sa.Column("policy_version", sa.Integer(), nullable=False),
        sa.Column("basis_url", sa.Text(), nullable=False),
        sa.Column("checked_at", _UTC, nullable=False),
        sa.Column("effective_from", _UTC, nullable=True),
        sa.Column("effective_to", _UTC, nullable=True),
        sa.Column("retention", sa.Text(), nullable=True),
        sa.Column("created_at", _UTC, nullable=False, server_default=sa.func.now()),
        sa.Column(
            "updated_at",
            _UTC,
            nullable=False,
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
        sa.CheckConstraint(
            "policy_version >= 1", name="ck_data_usage_policies_version"
        ),
        sa.CheckConstraint(
            "effective_to IS NULL OR effective_from IS NULL OR effective_to > effective_from",
            name="ck_data_usage_policies_effective_range",
        ),
        sa.UniqueConstraint(
            "provider_id",
            "dataset_identifier",
            "policy_version",
            name="uq_data_usage_policies_provider_dataset_version",
        ),
    )
    op.create_index(
        "ix_data_usage_policies_provider_id", "data_usage_policies", ["provider_id"]
    )

    op.create_table(
        "data_usage_policy_purposes",
        sa.Column(
            "policy_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("data_usage_policies.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("allowed", sa.Boolean(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.UniqueConstraint(
            "policy_id", "purpose", name="uq_policy_purposes_policy_purpose"
        ),
    )

    op.create_table(
        "provider_place_refs",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column(
            "provider_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("data_providers.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column(
            "store_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("first_seen_at", _UTC, nullable=False),
        sa.Column("last_seen_at", _UTC, nullable=False),
        sa.Column("created_at", _UTC, nullable=False, server_default=sa.func.now()),
        sa.Column(
            "updated_at",
            _UTC,
            nullable=False,
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
        sa.CheckConstraint(
            "last_seen_at IS NULL OR first_seen_at IS NULL OR last_seen_at >= first_seen_at",
            name="ck_provider_place_refs_seen_range",
        ),
        sa.UniqueConstraint(
            "provider_id",
            "external_id",
            name="uq_provider_place_refs_provider_external",
        ),
    )
    op.create_index(
        "ix_provider_place_refs_provider_id", "provider_place_refs", ["provider_id"]
    )
    op.create_index(
        "ix_provider_place_refs_external_id", "provider_place_refs", ["external_id"]
    )
    op.create_index(
        "ix_provider_place_refs_store_id", "provider_place_refs", ["store_id"]
    )

    op.create_table(
        "place_observations",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column(
            "ref_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("provider_place_refs.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("batch_id", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column(
            "policy_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("data_usage_policies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("collected_at", _UTC, nullable=False),
        sa.Column("provider_stated_at", _UTC, nullable=True),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("category", sa.Text(), nullable=True),
        sa.Column("latitude", sa.Float(), nullable=True),
        sa.Column("longitude", sa.Float(), nullable=True),
        sa.Column("source_reference", sa.Text(), nullable=True),
        sa.Column("created_at", _UTC, nullable=False, server_default=sa.func.now()),
        sa.Column(
            "updated_at",
            _UTC,
            nullable=False,
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
        sa.CheckConstraint(
            "(latitude IS NULL OR longitude IS NULL)"
            " OR (latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180)",
            name="ck_place_observations_coordinates",
        ),
        sa.UniqueConstraint(
            "batch_id", "ref_id", name="uq_place_observations_batch_ref"
        ),
    )
    op.create_index("ix_place_observations_ref_id", "place_observations", ["ref_id"])
    op.create_index(
        "ix_place_observations_batch_id", "place_observations", ["batch_id"]
    )
    op.create_index(
        "ix_place_observations_policy_id", "place_observations", ["policy_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_place_observations_policy_id", table_name="place_observations")
    op.drop_index("ix_place_observations_batch_id", table_name="place_observations")
    op.drop_index("ix_place_observations_ref_id", table_name="place_observations")
    op.drop_table("place_observations")

    op.drop_index("ix_provider_place_refs_store_id", table_name="provider_place_refs")
    op.drop_index(
        "ix_provider_place_refs_external_id", table_name="provider_place_refs"
    )
    op.drop_index(
        "ix_provider_place_refs_provider_id", table_name="provider_place_refs"
    )
    op.drop_table("provider_place_refs")

    op.drop_table("data_usage_policy_purposes")
    op.drop_index(
        "ix_data_usage_policies_provider_id", table_name="data_usage_policies"
    )
    op.drop_table("data_usage_policies")

    op.drop_index("ix_data_providers_status", table_name="data_providers")
    op.drop_index("ix_data_providers_provider_code", table_name="data_providers")
    op.drop_table("data_providers")

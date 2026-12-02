"""Promotion revisions and publication records (007, additive)."""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID

from alembic import op

revision = "007"
down_revision = "006"
branch_labels = None
depends_on = None

_UTC = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "promotions",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column(
            "brand_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", _UTC, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", _UTC, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_promotions_brand_id", "promotions", ["brand_id"])

    op.create_table(
        "promotion_revisions",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column(
            "promotion_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("promotions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("candidate_json", JSONB, nullable=False),
        sa.Column("candidate_fingerprint", sa.Text(), nullable=False),
        sa.Column("validation_status", sa.Text(), nullable=True),
        sa.Column(
            "content_version_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("content_versions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("content_hash", sa.Text(), nullable=True),
        sa.Column("validated_at", _UTC, nullable=True),
        sa.Column("validator_version", sa.Text(), nullable=True),
        sa.Column("rules_version", sa.Text(), nullable=True),
        sa.Column("created_at", _UTC, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint(
            "promotion_id", "revision_number", name="uq_promotion_revisions_revision"
        ),
        sa.CheckConstraint(
            "validation_status IS NULL OR validation_status IN ('VALIDATED','REVIEW_REQUIRED','REJECTED')",
            name="ck_promotion_revisions_status",
        ),
    )
    op.create_index(
        "ix_promotion_revisions_promotion_id", "promotion_revisions", ["promotion_id"]
    )
    op.create_index(
        "ix_promotion_revisions_content_version_id",
        "promotion_revisions",
        ["content_version_id"],
    )

    op.create_table(
        "promotion_items",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column(
            "revision_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("promotion_revisions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("item_name", sa.Text(), nullable=True),
        sa.Column("benefit_kind", sa.Text(), nullable=False),
        sa.Column("list_price_krw", sa.Integer(), nullable=True),
        sa.Column("sale_price_krw", sa.Integer(), nullable=True),
        sa.Column("purchase_quantity", sa.Integer(), nullable=True),
        sa.Column("free_quantity", sa.Integer(), nullable=True),
        sa.Column("claimed_discount_percent", sa.Integer(), nullable=True),
        sa.Column("unresolved_fields", JSONB, nullable=False),
        sa.UniqueConstraint(
            "revision_id", "position", name="uq_promotion_items_revision_position"
        ),
        sa.CheckConstraint(
            "benefit_kind IN ('DISCOUNT','BUNDLE','GIFT','COUPON')",
            name="ck_promotion_items_kind",
        ),
        sa.CheckConstraint(
            "(purchase_quantity IS NULL AND free_quantity IS NULL) OR "
            "(purchase_quantity >= 1 AND free_quantity >= 0)",
            name="ck_promotion_items_quantity_relationship",
        ),
        sa.CheckConstraint(
            "list_price_krw IS NULL OR list_price_krw >= 0",
            name="ck_promotion_items_list_price",
        ),
        sa.CheckConstraint(
            "sale_price_krw IS NULL OR sale_price_krw >= 0",
            name="ck_promotion_items_sale_price",
        ),
        sa.CheckConstraint(
            "claimed_discount_percent IS NULL OR (claimed_discount_percent BETWEEN 0 AND 100)",
            name="ck_promotion_items_discount_percent",
        ),
    )
    op.create_index(
        "ix_promotion_items_revision_id", "promotion_items", ["revision_id"]
    )

    op.create_table(
        "promotion_rules",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column(
            "promotion_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("promotions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("rule_type", sa.Text(), nullable=False),
        sa.Column("rule_value", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "rule_type IN ('TIME','PAYMENT','COUPON','MEMBERSHIP','OTHER')",
            name="ck_promotion_rules_type",
        ),
        sa.CheckConstraint("rule_value <> ''", name="ck_promotion_rules_value"),
    )
    op.create_index(
        "ix_promotion_rules_promotion_id", "promotion_rules", ["promotion_id"]
    )

    op.create_table(
        "promotion_scopes",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column(
            "promotion_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("promotions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("scope_type", sa.Text(), nullable=False),
        sa.Column("scope_complete", sa.Text(), nullable=False),
        sa.UniqueConstraint("promotion_id", name="uq_promotion_scopes_promotion"),
        sa.CheckConstraint(
            "scope_type IN ('ALL_STORES','ALL_EXCEPT','SELECTED_STORES','REGIONAL','UNKNOWN')",
            name="ck_promotion_scopes_type",
        ),
        sa.CheckConstraint(
            "scope_complete IN ('COMPLETE','INCOMPLETE','UNKNOWN')",
            name="ck_promotion_scopes_completeness",
        ),
    )
    op.create_index(
        "ix_promotion_scopes_promotion_id", "promotion_scopes", ["promotion_id"]
    )

    op.create_table(
        "promotion_store_rules",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column(
            "promotion_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("promotions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("direction", sa.Text(), nullable=False),
        sa.Column("store_label", sa.Text(), nullable=False),
        sa.Column(
            "resolved_store_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("stores.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("source_evidence", sa.Text(), nullable=True),
        sa.Column("created_at", _UTC, nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "direction IN ('INCLUDED','EXCLUDED')",
            name="ck_promotion_store_rules_direction",
        ),
        sa.CheckConstraint("store_label <> ''", name="ck_promotion_store_rules_label"),
    )
    op.create_index(
        "ix_promotion_store_rules_promotion_id",
        "promotion_store_rules",
        ["promotion_id"],
    )
    op.create_index(
        "ix_promotion_store_rules_resolved_store_id",
        "promotion_store_rules",
        ["resolved_store_id"],
    )

    op.create_table(
        "promotion_evidence",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column(
            "promotion_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("promotions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("field_path", sa.Text(), nullable=False),
        sa.Column("quote", sa.Text(), nullable=False),
        sa.Column(
            "content_version_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("content_versions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("block_id", sa.Text(), nullable=True),
        sa.Column("asset_sha256", sa.Text(), nullable=True),
        sa.CheckConstraint("field_path <> ''", name="ck_promotion_evidence_field"),
        sa.CheckConstraint("quote <> ''", name="ck_promotion_evidence_quote"),
    )
    op.create_index(
        "ix_promotion_evidence_promotion_id", "promotion_evidence", ["promotion_id"]
    )
    op.create_index(
        "ix_promotion_evidence_content_version_id",
        "promotion_evidence",
        ["content_version_id"],
    )

    op.create_table(
        "validation_results",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column(
            "revision_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("promotion_revisions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "content_version_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("content_versions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("validator_version", sa.Text(), nullable=False),
        sa.Column("rules_version", sa.Text(), nullable=False),
        sa.Column("evaluated_at", _UTC, nullable=False),
        sa.Column("checks", JSONB, nullable=False),
        sa.Column("issues", JSONB, nullable=False),
        sa.Column("candidate_fingerprint", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('VALIDATED','REVIEW_REQUIRED','REJECTED')",
            name="ck_validation_results_status",
        ),
    )
    op.create_index(
        "ix_validation_results_revision_id", "validation_results", ["revision_id"]
    )
    op.create_index(
        "ix_validation_results_content_version_id",
        "validation_results",
        ["content_version_id"],
    )

    op.create_table(
        "store_promotions",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column(
            "store_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "promotion_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("promotions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("reason_codes", JSONB, nullable=False),
        sa.Column("evidence_refs", JSONB, nullable=False),
        sa.Column("decision_source", sa.Text(), nullable=False),
        sa.Column("updated_at", _UTC, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint(
            "store_id", "promotion_id", name="uq_store_promotions_store_promotion"
        ),
        sa.CheckConstraint(
            "status IN ('CONFIRMED','UNCERTAIN','EXCLUDED')",
            name="ck_store_promotions_status",
        ),
        sa.CheckConstraint(
            "decision_source IN ('AUTO','MANUAL')", name="ck_store_promotions_source"
        ),
    )
    op.create_index("ix_store_promotions_store_id", "store_promotions", ["store_id"])
    op.create_index(
        "ix_store_promotions_promotion_id", "store_promotions", ["promotion_id"]
    )

    op.create_table(
        "publication_records",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column(
            "promotion_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("promotions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "store_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "promotion_revision_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("promotion_revisions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "validation_result_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("validation_results.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("bucket", sa.Text(), nullable=False),
        sa.Column("reason_codes", JSONB, nullable=False),
        sa.Column("projection", JSONB, nullable=True),
        sa.Column("projection_hash", sa.Text(), nullable=True),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("evaluated_at", _UTC, nullable=False),
        sa.Column("retired_at", _UTC, nullable=True),
        sa.Column("created_at", _UTC, nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "bucket IN ('CONFIRMED_LIST','UNCERTAIN_LIST','UPCOMING_LIST','HIDDEN')",
            name="ck_publication_records_bucket",
        ),
        sa.UniqueConstraint(
            "idempotency_key", name="uq_publication_records_idempotency"
        ),
        sa.CheckConstraint(
            "projection IS NOT NULL OR bucket <> 'CONFIRMED_LIST'",
            name="ck_publication_records_projection_required",
        ),
    )
    op.create_index(
        "ix_publication_records_store_evaluated",
        "publication_records",
        ["store_id", "evaluated_at"],
    )


def downgrade() -> None:
    op.drop_table("publication_records")
    op.drop_table("store_promotions")
    op.drop_table("validation_results")
    op.drop_table("promotion_evidence")
    op.drop_table("promotion_store_rules")
    op.drop_table("promotion_scopes")
    op.drop_table("promotion_rules")
    op.drop_table("promotion_items")
    op.drop_table("promotion_revisions")
    op.drop_table("promotions")

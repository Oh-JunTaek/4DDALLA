"""ORM models for promotion revisions, applicability and publication records.

Revision 007 adds these tables in addition to the content/extraction tables in
``app.db.models_persistence``.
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


class Promotion(Base):
    """Logical promotion identity; the physical content-materialized row lives in
    promotion_revisions and the public projection in publication_records."""

    __tablename__ = "promotions"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    brand_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("brands.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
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
    cancelled_at: Mapped[datetime.datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True
    )


class StoreDisplayState(Base):
    """Current store-side publication state; absence is deliberately blocking.

    A row is an authority snapshot, not a projection.  A missing row means the
    store's operational, permission, or revalidation state has not been
    established, so readers must fail closed rather than infer a safe default.
    """

    __tablename__ = "store_display_state"

    store_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("stores.id", ondelete="CASCADE"),
        primary_key=True,
    )
    operational_state: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    emergency_blocked: Mapped[bool] = mapped_column(
        sa.Boolean(), nullable=False, server_default=sa.false()
    )
    display_permission: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    display_permission_expires_at: Mapped[datetime.datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True
    )
    revalidation_required: Mapped[bool] = mapped_column(
        sa.Boolean(), nullable=False, server_default=sa.false()
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.func.now(),
    )

    __table_args__ = (
        sa.CheckConstraint(
            "operational_state IN ('OPEN','CLOSED','UNKNOWN')",
            name="ck_store_display_state_operational",
        ),
        sa.CheckConstraint(
            "display_permission IN ('GRANTED','NOT_GRANTED','REVOKED')",
            name="ck_store_display_state_display_permission",
        ),
    )


class PromotionRevision(Base):
    __tablename__ = "promotion_revisions"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    promotion_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("promotions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    revision_number: Mapped[int] = mapped_column(sa.Integer(), nullable=False)
    candidate_json: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    candidate_fingerprint: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    validation_status: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    content_version_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("content_versions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    content_hash: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    validated_at: Mapped[datetime.datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True
    )
    validator_version: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    rules_version: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )

    __table_args__ = (
        sa.UniqueConstraint(
            "promotion_id", "revision_number", name="uq_promotion_revisions_revision"
        ),
        sa.CheckConstraint(
            "validation_status IS NULL OR validation_status IN "
            "('VALIDATED','REVIEW_REQUIRED','REJECTED')",
            name="ck_promotion_revisions_status",
        ),
    )


class PromotionItem(Base):
    __tablename__ = "promotion_items"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    revision_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("promotion_revisions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    position: Mapped[int] = mapped_column(sa.Integer(), nullable=False)
    item_name: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    benefit_kind: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    list_price_krw: Mapped[int | None] = mapped_column(sa.Integer(), nullable=True)
    sale_price_krw: Mapped[int | None] = mapped_column(sa.Integer(), nullable=True)
    purchase_quantity: Mapped[int | None] = mapped_column(sa.Integer(), nullable=True)
    free_quantity: Mapped[int | None] = mapped_column(sa.Integer(), nullable=True)
    claimed_discount_percent: Mapped[int | None] = mapped_column(
        sa.Integer(), nullable=True
    )
    unresolved_fields: Mapped[list[str]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        sa.UniqueConstraint(
            "revision_id", "position", name="uq_promotion_items_revision_position"
        ),
        sa.CheckConstraint(
            "benefit_kind IN ('DISCOUNT','BUNDLE','GIFT','COUPON')",
            name="ck_promotion_items_kind",
        ),
        sa.CheckConstraint(
            "purchase_quantity IS NULL AND free_quantity IS NULL OR "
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
            "claimed_discount_percent IS NULL OR "
            "(claimed_discount_percent BETWEEN 0 AND 100)",
            name="ck_promotion_items_discount_percent",
        ),
    )


class PromotionRule(Base):
    __tablename__ = "promotion_rules"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    promotion_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("promotions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    rule_type: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    rule_value: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    description: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)

    __table_args__ = (
        sa.CheckConstraint(
            "rule_type IN ('TIME','PAYMENT','COUPON','MEMBERSHIP','OTHER')",
            name="ck_promotion_rules_type",
        ),
        sa.CheckConstraint("rule_value <> ''", name="ck_promotion_rules_value"),
    )


class PromotionScope(Base):
    __tablename__ = "promotion_scopes"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    promotion_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("promotions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    scope_type: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    scope_complete: Mapped[str] = mapped_column(sa.Text(), nullable=False)

    __table_args__ = (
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


class PromotionStoreRule(Base):
    __tablename__ = "promotion_store_rules"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    promotion_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("promotions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    direction: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    store_label: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    resolved_store_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("stores.id", ondelete="SET NULL"),
        nullable=True,
    )
    source_evidence: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )

    __table_args__ = (
        sa.CheckConstraint(
            "direction IN ('INCLUDED','EXCLUDED')",
            name="ck_promotion_store_rules_direction",
        ),
        sa.CheckConstraint("store_label <> ''", name="ck_promotion_store_rules_label"),
    )


class PromotionEvidence(Base):
    __tablename__ = "promotion_evidence"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    promotion_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("promotions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    field_path: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    quote: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    content_version_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("content_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    block_id: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    asset_sha256: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)

    __table_args__ = (
        sa.CheckConstraint("field_path <> ''", name="ck_promotion_evidence_field"),
        sa.CheckConstraint("quote <> ''", name="ck_promotion_evidence_quote"),
    )


class ValidationResult(Base):
    __tablename__ = "validation_results"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    revision_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("promotion_revisions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    content_version_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("content_versions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    status: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    validator_version: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    rules_version: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    evaluated_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False
    )
    checks: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    issues: Mapped[list[object]] = mapped_column(JSONB, nullable=False)
    candidate_fingerprint: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)

    __table_args__ = (
        sa.CheckConstraint(
            "status IN ('VALIDATED','REVIEW_REQUIRED','REJECTED')",
            name="ck_validation_results_status",
        ),
    )


class StorePromotion(Base):
    __tablename__ = "store_promotions"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    store_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("stores.id", ondelete="RESTRICT"),
        nullable=False,
    )
    promotion_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("promotions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    reason_codes: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    evidence_refs: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    decision_source: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    updated_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )

    __table_args__ = (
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


class PublicationRecord(Base):
    __tablename__ = "publication_records"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    promotion_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("promotions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    store_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("stores.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    promotion_revision_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("promotion_revisions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    validation_result_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("validation_results.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    bucket: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    reason_codes: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    projection: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    projection_hash: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    evaluated_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False
    )
    retired_at: Mapped[datetime.datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )

    __table_args__ = (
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
        sa.Index(
            "ix_publication_records_store_evaluated",
            "store_id",
            "evaluated_at",
        ),
    )

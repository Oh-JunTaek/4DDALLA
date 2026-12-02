"""SQLAlchemy 2.x ORM models for the 4 DDALLA domain layer.

Tables:

- P1-DATA-01 first domain set (``alembic`` revision ``002``):
  ``brands``, ``stores``, ``store_aliases``, ``sources``, ``source_links``,
  ``source_evidence`` — see ``Docs/P1-DATA-01-physical-draft.md``.
- P2-STORE-05 place-provider/storage foundation (``alembic`` revision ``003``):
  ``data_providers``, ``data_usage_policies`` +
  ``data_usage_policy_purposes``, ``provider_place_refs``, ``place_observations``.

Physical decisions follow ``Docs/DATA_MODEL.md``; values the documents leave
open -- channel/category/operational taxonomies, policy purpose states,
address representation, source-reference format -- are deliberately
unconstrained/documented here as follow-ups instead of being invented. The
models target the PostgreSQL + PostGIS stack (ADR-004).
"""

from __future__ import annotations

import datetime
import uuid

import sqlalchemy as sa
from geoalchemy2 import Geography
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base

__all__ = [
    "Brand",
    "DataSource",
    "DataSourcePolicy",
    "DataSourcePolicyPurpose",
    "PlaceObservation",
    "ProviderPlaceRef",
    "Source",
    "SourceAccessGrant",
    "SourceEvidence",
    "SourceLink",
    "Store",
    "StoreAlias",
]


def _uuid4() -> uuid.UUID:
    return uuid.uuid4()


class Brand(Base):
    __tablename__ = "brands"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    canonical_name: Mapped[str] = mapped_column(sa.Text(), nullable=False, index=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.func.now(),
        onupdate=sa.func.now(),
    )


class Store(Base):
    __tablename__ = "stores"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    brand_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("brands.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    category: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    operational_status: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    # spatial_index=False: GeoAlchemy2's implicit index is not requested; the
    # single named GiST index lives in __table_args__ below (name parity with
    # alembic 002 -- avoids duplicate spatial indexes and autogenerate churn)
    location: Mapped[str | None] = mapped_column(  # type: ignore[assignment]
        Geography(geometry_type="POINT", srid=4326, spatial_index=False), nullable=True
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
        sa.Index("ix_stores_location_gist", "location", postgresql_using="gist"),
    )


class StoreAlias(Base):
    __tablename__ = "store_aliases"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    store_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("stores.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    alias: Mapped[str] = mapped_column(sa.Text(), nullable=False, index=True)
    valid_from: Mapped[datetime.datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True
    )
    valid_to: Mapped[datetime.datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True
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
        sa.CheckConstraint(
            "valid_to IS NULL OR valid_from IS NULL OR valid_to > valid_from",
            name="ck_store_aliases_valid_range",
        ),
    )


class Source(Base):
    __tablename__ = "sources"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    channel_type: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    canonical_url: Mapped[str] = mapped_column(sa.Text(), nullable=False, index=True)
    collection_permission: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    permitted_method: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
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
        sa.CheckConstraint(
            "collection_permission IN ('ALLOWED','RESTRICTED','UNKNOWN')",
            name="ck_sources_collection_permission",
        ),
    )


class SourceLink(Base):
    __tablename__ = "source_links"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("sources.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    brand_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("brands.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    store_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("stores.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    identity_status: Mapped[str] = mapped_column(sa.Text(), nullable=False)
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
        sa.CheckConstraint(
            "(brand_id IS NOT NULL) <> (store_id IS NOT NULL)",
            name="ck_source_links_exclusive_target",
        ),
        sa.CheckConstraint(
            "identity_status IN ('VERIFIED','REVIEW_REQUIRED','REJECTED')",
            name="ck_source_links_identity_status",
        ),
    )


class SourceAccessGrant(Base):
    __tablename__ = "source_access_grants"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("sources.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    purpose: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    allowed: Mapped[bool] = mapped_column(sa.Boolean(), nullable=False)
    scope: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    evidence_ref: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    decided_by: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    decided_at: Mapped[datetime.datetime] = mapped_column(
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
        sa.CheckConstraint(
            "purpose IN ('COLLECTION','STORAGE','PROCESSING','INTERNAL_ANALYSIS',"
            "'SERVICE_DISPLAY','EXTERNAL_AI_TRANSFER','REDISTRIBUTION',"
            "'COMMERCIAL_USE')",
            name="ck_source_access_grants_purpose",
        ),
    )


class SourceEvidence(Base):
    __tablename__ = "source_evidence"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("sources.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    evidence_type: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    evidence_ref: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    verified_at: Mapped[datetime.datetime] = mapped_column(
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


class DataSource(Base):
    """A place-data provider whose terms still have to be evidenced.

    ``provider_id`` is the internal key; ``provider_code`` is a stable,
    provider-issued/designated code (kept separate from the external place IDs
    held in ``provider_place_refs``). Status is a registration lifecycle
    state, not a rights verdict.
    """

    __tablename__ = "data_providers"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    provider_code: Mapped[str] = mapped_column(sa.Text(), nullable=False, index=True)
    name: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    status: Mapped[str] = mapped_column(sa.Text(), nullable=False, index=True)
    endpoint_base: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    contract_version: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    docs_checked_at: Mapped[datetime.datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True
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
        sa.CheckConstraint(
            "status IN ('ACTIVE','INACTIVE','RETIRED')",
            name="ck_data_providers_status",
        ),
    )


class DataSourcePolicy(Base):
    """Versioned, evidence-bearing usage policy for a data source/dataset.

    ``basis_url`` and ``checked_at`` are mandatory: a policy without an
    identified basis cannot support a storage decision. ``allow`` states live
    in ``data_usage_policy_purposes`` (per purpose, default deny: a purpose
    with no row is not allowed). ``effective_from``/``effective_to`` and
    ``retention`` implement 적용 기간·보존 조건; ``dataset_identifier`` NULL
    means a provider-wide policy.
    """

    __tablename__ = "data_usage_policies"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    provider_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("data_providers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    dataset_identifier: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    policy_version: Mapped[int] = mapped_column(sa.Integer(), nullable=False)
    basis_url: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    checked_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False
    )
    effective_from: Mapped[datetime.datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True
    )
    effective_to: Mapped[datetime.datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True
    )
    retention: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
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
            "provider_id",
            "dataset_identifier",
            "policy_version",
            name="uq_data_usage_policies_provider_dataset_version",
        ),
        sa.CheckConstraint(
            "policy_version >= 1", name="ck_data_usage_policies_version"
        ),
        sa.CheckConstraint(
            "effective_to IS NULL OR effective_from IS NULL OR effective_to > effective_from",
            name="ck_data_usage_policies_effective_range",
        ),
    )


class DataSourcePolicyPurpose(Base):
    """한 정책 버전의 **목적별** 결정. 기본키 ``(policy_id, purpose)``.

    정책 버전 안에서 목적(저장·표시·가공 등)은 서로 독립적으로 판정되므로 한
    버전에 여러 목적 행을 가질 수 있다. 목적 행 부재 = 기본 거부. 값은 보관
    안정 계약 토큰이며 한국어 표기는 설명일 뿐 값 텍스트가 아니다.
    """

    __tablename__ = "data_usage_policy_purposes"

    policy_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("data_usage_policies.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    purpose: Mapped[str] = mapped_column(sa.Text(), nullable=False, primary_key=True)
    allowed: Mapped[bool] = mapped_column(sa.Boolean(), nullable=False)
    note: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)


class ProviderPlaceRef(Base):
    """External place ID of one provider <-> internal ``stores.id``.

    ``external_id`` stays external: it is never an internal key and carries no
    identity semantics beyond linking this provider's record to our store.
    UNIQUE(provider_id, external_id) per DATA_MODEL §4.
    """

    __tablename__ = "provider_place_refs"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    provider_id: Mapped[uuid.UUID] = mapped_column(  # type: ignore[assignment]
        PGUUID(as_uuid=True),
        sa.ForeignKey("data_providers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    external_id: Mapped[str] = mapped_column(sa.Text(), nullable=False, index=True)
    store_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("stores.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    first_seen_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False
    )
    last_seen_at: Mapped[datetime.datetime] = mapped_column(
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
            "provider_id",
            "external_id",
            name="uq_provider_place_refs_provider_external",
        ),
        sa.CheckConstraint(
            "last_seen_at IS NULL OR first_seen_at IS NULL OR last_seen_at >= first_seen_at",
            name="ck_provider_place_refs_seen_range",
        ),
    )


class PlaceObservation(Base):
    """One provider batch's observed values for one provider place ref.

    Stores ``collected_at`` (when we collected) separately from
    ``provider_stated_at`` (the provider's own as-of/기준일, when it supplies
    one). Reproducing the same batch is a no-op because of the
    (batch, ref) unique key; content changes across batches are separate rows
    (관리가 정책으로 결정되기 전 기본 보존). ``policy_id`` pins the policy
    version that allowed taking the observation. Values are nullable: an
    observation is valid without the provider having supplied every field.
    """

    __tablename__ = "place_observations"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=_uuid4
    )
    ref_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("provider_place_refs.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    batch_id: Mapped[str] = mapped_column(sa.Text(), nullable=False, index=True)
    source: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    policy_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("data_usage_policies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    collected_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False
    )
    provider_stated_at: Mapped[datetime.datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True
    )
    display_name: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    address: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    category: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    latitude: Mapped[float | None] = mapped_column(sa.Float(), nullable=True)
    longitude: Mapped[float | None] = mapped_column(sa.Float(), nullable=True)
    source_reference: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    # P2-STORE-05/06 가이드 필드 확장(선택 누락=NULL). ``address``는 도로명주소
    # 후보 계약, ``jibun_address``는 지번주소. ``provider_stated_period``는 원시
    # 월 문자열(예: "202503")이며 임의 일자 변환·추론하지 않는다. 업종 코드는
    # 공급자 원문 값.
    branch_name: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    jibun_address: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    building_name: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    floor: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    unit: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    category_large: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    category_mid: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    category_small: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    service_category: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    provider_stated_period: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    dataset_identifier: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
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
            "batch_id", "ref_id", name="uq_place_observations_batch_ref"
        ),
    )


# Persistence/extension models live in their own module to keep this file
# focused on the core domain.  They are re-exported here so callers can keep
# using ``app.db.models``.
from . import (
    models_persistence,  # noqa: F401
    models_promotion,  # noqa: F401
)
from .models_persistence import (  # noqa: F401
    CollectionAttempt,
    CollectionJob,
    ContentAccessEvent,
    ContentAsset,
    ContentBlock,
    ContentVersion,
    ErrorEvent,
    ExtractionCandidate,
    ExtractionRun,
    SourceCheckpoint,
    SourceContent,
)
from .models_promotion import (  # noqa: F401
    Promotion,
    PromotionEvidence,
    PromotionItem,
    PromotionRevision,
    PromotionRule,
    PromotionScope,
    PromotionStoreRule,
    PublicationRecord,
    StoreDisplayState,
    StorePromotion,
    ValidationResult,
)

"""End-to-end StoreDiscovery output -> StoreStorage -> gated read -> SourceDiscovery.

Runs only with a live database (``DATABASE_URL``); the transaction rolls back,
so the database is untouched. Store and source fixtures are synthetic.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy.orm import Session

from app.contracts.enums import DataUseRights, ExecutionStatus, PolicyPurpose
from app.db import models
from app.db.engine import create_db_engine
from app.discovery import (
    SourceDiscovery,
    SourceDiscoveryInput,
    SyntheticSourceSearchProvider,
)
from app.discovery.contracts import (
    ProviderPlaceRef,
    StoreCandidate,
    StoreDiscoveryResult,
)
from app.storage import StoreStorage, find_stores_within, get_store_view

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()


@pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
def test_store_chain_to_source_candidates() -> None:
    engine = create_db_engine(DATABASE_URL)
    session = Session(engine)
    try:
        suffix = uuid.uuid4().hex[:8]
        provider = models.DataSource(
            provider_code=f"integration.{suffix}",
            name="integration",
            status="ACTIVE",
        )
        session.add(provider)
        session.flush()
        policy = models.DataSourcePolicy(
            provider_id=provider.id,
            dataset_identifier=None,
            policy_version=1,
            basis_url="https://example.invalid/integration",
            checked_at=datetime(2026, 12, 1, tzinfo=UTC),
        )
        session.add(policy)
        session.flush()
        session.add_all(
            [
                models.DataSourcePolicyPurpose(
                    policy_id=policy.id,
                    purpose=PolicyPurpose.STORAGE.value,
                    allowed=True,
                ),
                models.DataSourcePolicyPurpose(
                    policy_id=policy.id,
                    purpose=PolicyPurpose.SERVICE_DISPLAY.value,
                    allowed=True,
                ),
            ]
        )
        session.flush()

        candidate = StoreCandidate(
            region_id="integration",
            display_name="Integration Synthetic",
            latitude=37.497900,
            longitude=127.098300,
            provider_refs=(
                ProviderPlaceRef(
                    provider_id=provider.provider_code,
                    external_id=f"ext-{suffix}",
                ),
            ),
            source_category="카페",
            data_use=DataUseRights.STORE_ALLOWED,
            approx_distance_m=0,
        )
        discovery = StoreDiscoveryResult(
            region_id="integration",
            radius_m=800,
            status=ExecutionStatus.SUCCESS,
            candidates=[candidate],
        )

        report = StoreStorage(session).store(
            discovery,
            batch_id=f"integration-{suffix}",
            collected_at=datetime(2026, 12, 1, tzinfo=UTC),
            processed_at=datetime(2026, 12, 1, tzinfo=UTC),
            commit=False,
        )
        assert report.persisted > 0

        views = find_stores_within(
            session,
            center_latitude=37.497900,
            center_longitude=127.098300,
            radius_m=800,
            at=datetime(2026, 12, 1, tzinfo=UTC),
        )
        assert views, (
            "stored synthetic places must be readable through the gated read path"
        )
        assert all(view.store_id is not None for view in views)
        assert get_store_view(session, views[0].store_id)

        source_input = SourceDiscoveryInput(
            store_id=views[0].store_id,
            brand_id=None,
            authorized_terms=(views[0].display_name or "synthetic",),
            search_budget=1,
        )
        source_provider = SyntheticSourceSearchProvider()
        source_result = SourceDiscovery(
            {source_provider.provider_id: source_provider}
        ).execute(source_input)
        assert source_result.status is ExecutionStatus.SUCCESS
        assert source_result.candidates
        assert source_result.candidates[0].store_id == views[0].store_id
        assert (
            source_result.candidates[0].source_identity_status.value
            == "REVIEW_REQUIRED"
        )
        assert source_result.candidates[0].url.startswith("https://example.com/")
        assert report.batch_id
    finally:
        session.rollback()
        session.close()
        engine.dispose()

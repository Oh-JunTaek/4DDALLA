"""End-to-end integration test for the service-scoped discovery chain.

The test runs only with a live ``DATABASE_URL`` and rolls back every write. It
covers the DB boundary (StoreStorage -> gated read), then crosses into the
discovery and monitoring contracts with synthetic content. No network or real
search provider is used.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.contracts.enums import (
    CollectionPermissionStatus,
    ContentClassification,
    DataUseRights,
    ExecutionStatus,
    PolicyPurpose,
    PromotionScopeType,
    ScopeCompleteness,
    SourceIdentityStatus,
)
from app.db import models
from app.db.engine import create_db_engine
from app.discovery import (
    FetchedContent,
    SourceDiscovery,
    SourceMonitor,
    SourceMonitorInput,
    SyntheticContentSource,
    SyntheticSourceSearchProvider,
    build_source_discovery_input,
)
from app.discovery.contracts import (
    ProviderPlaceRef,
    StoreCandidate,
    StoreDiscoveryResult,
)
from app.discovery.source_monitor import ISSUE_IDENTITY_UNVERIFIED
from app.promotion import (
    ContentAccessGrant,
    ContentBlock,
    ContentBlockKind,
    ContentEvidence,
    InMemoryContentRepository,
    PromotionExtractor,
    PromotionValidator,
    ScriptedExtractionModel,
)
from app.promotion.contracts import (
    BenefitKind,
    EvidenceAnchor,
    ExtractedItem,
    PromotionCandidateDraft,
)
from app.promotion.extraction import ExtractionModelResponse
from app.storage import StoreStorage, find_stores_within

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()


@pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
def test_storestorage_to_source_discovery_to_monitoring_gate() -> None:
    engine = create_db_engine(DATABASE_URL)
    session = Session(engine)
    suffix = uuid4().hex[:8]
    provider = None
    try:
        provider = models.DataSource(
            provider_code="monitor.integration." + suffix,
            name="monitor integration",
            status="ACTIVE",
        )
        session.add(provider)
        session.flush()
        policy = models.DataSourcePolicy(
            provider_id=provider.id,
            dataset_identifier=None,
            policy_version=1,
            basis_url="https://example.invalid/integration",
            checked_at=datetime(2026, 12, 2, tzinfo=UTC),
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
            display_name="Synthetic Monitor Cafe",
            latitude=37.497900,
            longitude=127.098300,
            provider_refs=(
                ProviderPlaceRef(
                    provider_id=provider.provider_code, external_id="ext-mon"
                ),
            ),
            source_category="Synthetic cafe",
            category_large="I2",
            category_mid="I212",
            category_small="I21201",
            data_use=DataUseRights.STORE_ALLOWED,
            approx_distance_m=0,
        )
        report = StoreStorage(session).store(
            StoreDiscoveryResult(
                region_id="integration",
                radius_m=800,
                status=ExecutionStatus.SUCCESS,
                candidates=[candidate],
            ),
            batch_id="monitor-chain-" + suffix,
            collected_at=datetime(2026, 12, 2, tzinfo=UTC),
            commit=False,
        )
        assert report.created == 1

        views = find_stores_within(
            session,
            center_latitude=37.497900,
            center_longitude=127.098300,
            radius_m=800,
            at=datetime(2026, 12, 2, tzinfo=UTC),
        )
        assert len(views) == 1
        discovery_input = build_source_discovery_input(views[0])
        assert discovery_input is not None

        search_provider = SyntheticSourceSearchProvider()
        search_result = SourceDiscovery(
            {search_provider.provider_id: search_provider}
        ).execute(discovery_input)
        assert search_result.status.value == "SUCCESS"
        assert search_result.candidates
        candidate_url = search_result.candidates[0].url

        # The discovery candidate is still REVIEW_REQUIRED/UNKNOWN. The monitor
        # must refuse it before touching the remote content.
        pending = SourceMonitorInput(
            source_id=uuid4(),
            url=candidate_url,
            store_id=views[0].store_id,
            channel_type="search-result",
            method="HTML",
            identity_status=SourceIdentityStatus.REVIEW_REQUIRED,
            collection_permission=CollectionPermissionStatus.UNKNOWN,
        )
        fetcher = SyntheticContentSource([])
        blocked = SourceMonitor(fetcher).execute(pending)
        assert blocked.status.value == "RESTRICTED"
        assert {issue.error_code for issue in blocked.issues} == {
            ISSUE_IDENTITY_UNVERIFIED
        }
        assert fetcher.requests == []

        # A verified/ALLOWED source is the only path that can reach the synthetic
        # collector. The test records this as test data, not an officiality claim.
        ready = SourceMonitorInput(
            source_id=uuid4(),
            url=candidate_url,
            store_id=views[0].store_id,
            channel_type="official_homepage",
            method="HTML",
            identity_status=SourceIdentityStatus.VERIFIED,
            collection_permission=CollectionPermissionStatus.ALLOWED,
        )
        monitor = SourceMonitor(
            SyntheticContentSource(
                [
                    FetchedContent(
                        url=candidate_url,
                        content_type="text/html",
                        body="<main><p>Synthetic offer</p></main>",
                    )
                ]
            )
        )
        observation = monitor.execute(ready)
        assert observation.status.value == "SUCCESS"
        assert observation.extraction_ref is not None
        assert observation.extraction_ref.content_hash

        evidence = ContentEvidence(
            content_id=uuid4(),
            version_number=1,
            source_id=observation.source_id,
            store_id=views[0].store_id,
            url=observation.url,
            content_hash=observation.extraction_ref.content_hash,
            observed_at=observation.extraction_ref.observed_at,
            blocks=(
                ContentBlock(
                    block_id="main",
                    kind=ContentBlockKind.HTML,
                    text="<main><p>Synthetic offer</p></main>",
                ),
            ),
            access=ContentAccessGrant(
                identity_status=SourceIdentityStatus.VERIFIED,
                collection_permission=CollectionPermissionStatus.ALLOWED,
                permitted_purposes=(PolicyPurpose.PROCESSING,),
            ),
        )
        assert evidence.content_hash == observation.extraction_ref.content_hash
        extractor = PromotionExtractor(
            InMemoryContentRepository([evidence]),
            ScriptedExtractionModel(
                [
                    ExtractionModelResponse(
                        candidates=(
                            PromotionCandidateDraft(
                                title="Synthetic offer",
                                items=(
                                    ExtractedItem(
                                        name="Synthetic item",
                                        benefit_kind=BenefitKind.DISCOUNT,
                                        list_price_krw=5000,
                                        sale_price_krw=4000,
                                    ),
                                ),
                                start_at=datetime(2026, 10, 1, tzinfo=UTC),
                                end_at=datetime(2026, 10, 31, tzinfo=UTC),
                                scope_type=PromotionScopeType.ALL_STORES,
                                scope_complete=ScopeCompleteness.COMPLETE,
                                evidence=(
                                    EvidenceAnchor(target="main", quote="Synthetic offer"),
                                ),
                            ),
                        ),
                        classification=ContentClassification.PROMOTION,
                    )
                ]
            )
        )
        extracted = extractor.execute(evidence.content_id)
        assert extracted.execution_status.value == "SUCCESS"
        assert len(extracted.candidates) == 1
        validation = PromotionValidator().validate(
            extracted.candidates[0],
            evidence,
            validated_at=datetime(2026, 12, 2, tzinfo=UTC),
        )
        assert validation.status.value == "VALIDATED"
    finally:
        session.rollback()
        session.close()
        engine.dispose()

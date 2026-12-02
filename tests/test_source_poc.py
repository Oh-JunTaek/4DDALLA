"""Integration tests for local official-source POC helpers."""

from __future__ import annotations

import os
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.db import models
from app.db.engine import create_db_engine
from app.discovery import FetchedContent, SyntheticContentSource
from app.discovery.source_poc import (
    collect_once,
    dry_run,
    inspect_source,
    list_sources,
    register_source,
    review_source,
)

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
URL_A = "https://example.invalid/synthetic-poc-a"


def _seed(session: Session) -> models.Brand:
    brand = models.Brand(canonical_name="POC " + uuid4().hex)
    session.add(brand)
    session.flush()
    return brand


@pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set (live tier)")
def test_register_review_dry_run_and_collect() -> None:
    engine = create_db_engine(DATABASE_URL)
    session = Session(engine)
    try:
        brand = _seed(session)
        registered = register_source(
            session,
            url=URL_A,
            channel_type="official_homepage",
            brand_id=str(brand.id),
            evidence_ref="manual-source-review",
        )
        session.commit()
        assert registered.identity_status == "REVIEW_REQUIRED"
        assert registered.collection_permission == "UNKNOWN"
        assert inspect_source(session, source_id=registered.source_id).missing
        assert not dry_run(session, source_id=registered.source_id).allowed

        reviewed = review_source(
            session,
            source_id=registered.source_id,
            verified=True,
            collection_permission="ALLOWED",
            purposes=("COLLECTION", "STORAGE", "PROCESSING"),
            evidence_ref="manual-review",
        )
        session.commit()
        assert reviewed.identity_status == "VERIFIED"
        assert reviewed.collection_permission == "ALLOWED"
        assert dry_run(session, source_id=registered.source_id).allowed
        rows = list_sources(session, brand_id=str(brand.id))
        assert len(rows) == 1
        assert rows[0].source_id == registered.source_id

        fetcher = SyntheticContentSource(
            [
                FetchedContent(
                    url=URL_A,
                    content_type="text/html; charset=utf-8",
                    body="<main><h1>Synthetic Latte</h1><p>Single cup 5,000 won</p></main>",
                )
            ]
        )
        result = collect_once(
            session,
            source_id=registered.source_id,
            worker_id="cli-worker",
            request_budget=1,
            fetcher=fetcher,
        )
        assert result.status == "SUCCESS"
    finally:
        session.rollback()
        session.close()
        engine.dispose()

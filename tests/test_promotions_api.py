"""DB-free tests for the development publication API boundary."""

from __future__ import annotations

from uuid import uuid4

import pytest


def test_publications_api_is_disabled_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.promotions_api import (
        PROMOTIONS_API_ENABLED_ENV,
        promotions_api_enabled,
    )

    monkeypatch.delenv(PROMOTIONS_API_ENABLED_ENV, raising=False)
    assert promotions_api_enabled() is False
    monkeypatch.setenv(PROMOTIONS_API_ENABLED_ENV, "1")
    assert promotions_api_enabled() is True
    monkeypatch.setenv(PROMOTIONS_API_ENABLED_ENV, "0")
    assert promotions_api_enabled() is False


def test_publication_projection_drops_internal_fields() -> None:
    from app.promotions_api import _publication_payload

    projection = _publication_payload(
        {
            "store_id": str(uuid4()),
            "store_name": "Synthetic Store",
            "promotion_id": str(uuid4()),
            "title": "Latte",
            "items": [],
            "publication_verified_at": "2026-12-02T00:00:00+00:00",
            "ocr_text": "should not leak",
            "review_notes": "should not leak",
            "policy_id": str(uuid4()),
        }
    )
    assert "ocr_text" not in projection
    assert "review_notes" not in projection
    assert "policy_id" not in projection


def test_list_query_rejects_invalid_radius_and_coordinates() -> None:
    from app.promotions_api import _check_list_query

    for args in (
        (91.0, 0.0, 800, 50),
        (0.0, 181.0, 800, 50),
        (0.0, 0.0, 900, 50),
        (0.0, 0.0, 800, 0),
    ):
        with pytest.raises(Exception) as excinfo:
            _check_list_query(*args)  # type: ignore[arg-type]
        assert getattr(excinfo.value, "status_code", None) == 422
    _check_list_query(-90.0, 180.0, 1000, 200)


def test_publications_api_mount_is_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    from app import promotions_api

    assert promotions_api.promotions_api_enabled() is False
    monkeypatch.setenv(promotions_api.PROMOTIONS_API_ENABLED_ENV, "1")
    assert promotions_api.promotions_api_enabled() is True


def test_publication_route_is_registered_on_router() -> None:
    from app.promotions_api import router

    assert router.prefix == "/api/v1"
    assert len(router.routes) >= 2


def test_query_contract_accepts_product_radii() -> None:
    from app.promotions_api import _check_list_query

    _check_list_query(0.0, 0.0, 800, 50)
    _check_list_query(0.0, 0.0, 1000, 200)

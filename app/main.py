"""4 DDALLA bootstrap - FastAPI application (P1-01A).

This ticket only establishes the minimal application and the shared contract
foundation (ENUMs, envelope skeleton) plus health/contract tests. No scraping,
no map/place API integration, no OCR/LLM connection, no automatic publication.

P1-DB-02 adds database error mapping only: connection/unavailable and
configuration failures surface as safe JSON errors and never include connection
strings or credentials.
"""

from __future__ import annotations

from fastapi import FastAPI

from app.db.dependencies import (
    database_configuration_handler,
    database_unavailable_handler,
)
from app.db.errors import DatabaseConfigurationError, DatabaseUnavailableError
from app.promotions_api import promotions_api_enabled
from app.promotions_api import router as promotions_router
from app.stores_api import router as stores_router
from app.stores_api import stores_api_enabled

app = FastAPI(
    title="4 DDALLA API",
    version="0.1.0",
    description=(
        "Bootstrap baseline: /health plus read-only development store-inspection "
        "endpoints (/api/v1/stores*) used only for development/operations "
        "verification — not a user-facing catalogue. Those endpoints are mounted "
        "only in explicit dev mode (env 4DDALLA_STORES_API_ENABLED=1); by default "
        "the paths are absent."
    ),
)

app.add_exception_handler(DatabaseUnavailableError, database_unavailable_handler)
app.add_exception_handler(DatabaseConfigurationError, database_configuration_handler)

# 개발/운영 검증용 매장 조회는 기본 비노출: 명시적 개발 모드에서만 마운트한다.
if stores_api_enabled():
    app.include_router(stores_router)

# Discount publication is a separate development surface; it is dark by default.
if promotions_api_enabled():
    app.include_router(promotions_router)


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness probe for the bootstrap baseline."""
    return {"status": "ok"}

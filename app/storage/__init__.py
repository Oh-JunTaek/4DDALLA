"""Store storage foundation package (P2-STORE-05 §9).

Exports the rights-gated, idempotent ``StoreStorage`` service and the pure
``plan_candidate`` decision function. Physical model and documented decisions:
``Docs/P2-STORE-05-physical-model.md``.
"""

from .service import (
    ERROR_PERSIST,
    SKIP_PROVIDER,
    SKIP_PROVIDER_INACTIVE,
    SKIP_RIGHTS,
    SaveDisposition,
    SaveReport,
    StoreStorage,
    plan_candidate,
)

__all__ = [
    "ERROR_PERSIST",
    "SKIP_PROVIDER",
    "SKIP_PROVIDER_INACTIVE",
    "SKIP_RIGHTS",
    "SaveDisposition",
    "SaveReport",
    "StoreStorage",
    "plan_candidate",
]

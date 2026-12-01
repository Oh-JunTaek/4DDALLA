"""Store storage foundation package (P2-STORE-05 §9 / PART A.6 read path).

Exports the rights-gated, idempotent ``StoreStorage`` write service, the pure
decision helpers, and the read-only ``find_stores_within`` projection.
Physical model and documented decisions: ``Docs/P2-STORE-05-physical-model.md``.

쓰기와 표시는 별개 판정이다: 저장 게이트가 통과해도 조회는 조회 시점의
``SERVICE_DISPLAY`` 정책 확인을 따로 요구한다.
"""

from .read import StoreView, find_stores_within, get_store_view
from .service import (
    ERROR_PERSIST,
    SKIP_CANDIDATE_DISPLAY_ONLY,
    SKIP_CANDIDATE_NOT_STORABLE,
    SKIP_CANDIDATE_UNCONFIRMED,
    SKIP_POLICY_AMBIGUOUS,
    SKIP_POLICY_DENIED,
    SKIP_POLICY_UNAVAILABLE,
    SKIP_PROVIDER,
    SKIP_PROVIDER_INACTIVE,
    SKIP_RIGHTS,
    SaveDisposition,
    SaveReport,
    StoreStorage,
    plan_candidate,
    select_storage_policy,
)

__all__ = [
    "ERROR_PERSIST",
    "SKIP_CANDIDATE_DISPLAY_ONLY",
    "SKIP_CANDIDATE_NOT_STORABLE",
    "SKIP_CANDIDATE_UNCONFIRMED",
    "SKIP_POLICY_AMBIGUOUS",
    "SKIP_POLICY_DENIED",
    "SKIP_POLICY_UNAVAILABLE",
    "SKIP_PROVIDER",
    "SKIP_PROVIDER_INACTIVE",
    "SKIP_RIGHTS",
    "SaveDisposition",
    "SaveReport",
    "StoreStorage",
    "StoreView",
    "find_stores_within",
    "get_store_view",
    "plan_candidate",
    "select_storage_policy",
]

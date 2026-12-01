from __future__ import annotations

import os

# 테스트 하네스 설정: 매장 조회 API는 프로덕션 기본이 비노출이지만, 테스트
# 클라이언트가 라우트를 검증할 수 있도록 명시적 개발 모드를 기본값으로 둔다
# (개별 테스트가 스위치 자체를 결정론적으로 검증). 프로덕션 기본값은 불변.
os.environ.setdefault("4DDALLA_STORES_API_ENABLED", "1")

from app.contracts.enums import (
    CollectionPermissionStatus,
    ContentClassification,
    ErrorSeverity,
    ExecutionStatus,
    MonitorChangeType,
    PromotionLifecycle,
    PromotionScopeType,
    PromotionValidationStatus,
    PublicationBucket,
    ScopeCompleteness,
    SourceIdentityStatus,
    StoreApplicabilityStatus,
)

EXPECTED_VALUES = {
    SourceIdentityStatus: {"VERIFIED", "REVIEW_REQUIRED", "REJECTED"},
    CollectionPermissionStatus: {"ALLOWED", "RESTRICTED", "UNKNOWN"},
    PromotionValidationStatus: {"VALIDATED", "REVIEW_REQUIRED", "REJECTED"},
    StoreApplicabilityStatus: {"CONFIRMED", "UNCERTAIN", "EXCLUDED"},
    PromotionLifecycle: {"UPCOMING", "ACTIVE", "ENDED", "CANCELLED", "UNKNOWN"},
    PublicationBucket: {"CONFIRMED_LIST", "UNCERTAIN_LIST", "UPCOMING_LIST", "HIDDEN"},
    ExecutionStatus: {"SUCCESS", "UNCHANGED", "PARTIAL", "FAILED", "RESTRICTED"},
    ContentClassification: {"PROMOTION", "NON_PROMOTION", "UNDETERMINED"},
    MonitorChangeType: {
        "NEW",
        "UPDATED",
        "ASSET_UPDATED",
        "MISSING_FROM_LIST",
        "UNAVAILABLE",
    },
    PromotionScopeType: {
        "ALL_STORES",
        "ALL_EXCEPT",
        "SELECTED_STORES",
        "REGIONAL",
        "UNKNOWN",
    },
    ScopeCompleteness: {"COMPLETE", "INCOMPLETE", "UNKNOWN"},
    ErrorSeverity: {"CRITICAL", "HIGH", "MEDIUM", "LOW"},
}


def test_enum_values_match_transcribed_contract() -> None:
    for enum_cls, expected in EXPECTED_VALUES.items():
        assert {member.value for member in enum_cls} == expected


def test_enum_members_are_strings() -> None:
    for enum_cls in EXPECTED_VALUES:
        assert issubclass(enum_cls, str)

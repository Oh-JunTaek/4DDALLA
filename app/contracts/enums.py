"""Shared Pydantic contract foundation (namespace 4ddalla.contracts.v1).

Skeleton for the common ENUM set used by all engine modules. Values are
transcribed from Docs/ENGINE_SPEC.md §2 ("상태값 단일 기준").
Do not change values without a contract change (ENGINE_SPEC.md §12).
"""

from __future__ import annotations

from enum import StrEnum


class SourceIdentityStatus(StrEnum):
    VERIFIED = "VERIFIED"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    REJECTED = "REJECTED"


class DataUseRights(StrEnum):
    """후보가 선언한 데이터 사용 권리 (엔진 차단용; 선언이지 판정이 아님).

    ``STORE_ALLOWED``=정책 범위 내 저장/표시 선언, ``DISPLAY_ONLY``=일시 표시만,
    ``UNKNOWN``=미확인 → 미확인을 해제로 해석하지 않는다. 실제 저장/표시는 서버
    정책 레지스터의 별개 게이트다. 값은 계약 토큰(호환).
    """

    STORE_ALLOWED = "STORE_ALLOWED"
    DISPLAY_ONLY = "DISPLAY_ONLY"
    UNKNOWN = "UNKNOWN"


class CollectionPermissionStatus(StrEnum):
    ALLOWED = "ALLOWED"
    RESTRICTED = "RESTRICTED"
    UNKNOWN = "UNKNOWN"


class PromotionValidationStatus(StrEnum):
    VALIDATED = "VALIDATED"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    REJECTED = "REJECTED"


class StoreApplicabilityStatus(StrEnum):
    CONFIRMED = "CONFIRMED"
    UNCERTAIN = "UNCERTAIN"
    EXCLUDED = "EXCLUDED"


class PromotionLifecycle(StrEnum):
    UPCOMING = "UPCOMING"
    ACTIVE = "ACTIVE"
    ENDED = "ENDED"
    CANCELLED = "CANCELLED"
    UNKNOWN = "UNKNOWN"


class PublicationBucket(StrEnum):
    CONFIRMED_LIST = "CONFIRMED_LIST"
    UNCERTAIN_LIST = "UNCERTAIN_LIST"
    UPCOMING_LIST = "UPCOMING_LIST"
    HIDDEN = "HIDDEN"


class ExecutionStatus(StrEnum):
    SUCCESS = "SUCCESS"
    UNCHANGED = "UNCHANGED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    RESTRICTED = "RESTRICTED"


class ContentClassification(StrEnum):
    PROMOTION = "PROMOTION"
    NON_PROMOTION = "NON_PROMOTION"
    UNDETERMINED = "UNDETERMINED"


class MonitorChangeType(StrEnum):
    NEW = "NEW"
    UPDATED = "UPDATED"
    ASSET_UPDATED = "ASSET_UPDATED"
    MISSING_FROM_LIST = "MISSING_FROM_LIST"
    UNAVAILABLE = "UNAVAILABLE"


class PromotionScopeType(StrEnum):
    ALL_STORES = "ALL_STORES"
    ALL_EXCEPT = "ALL_EXCEPT"
    SELECTED_STORES = "SELECTED_STORES"
    REGIONAL = "REGIONAL"
    UNKNOWN = "UNKNOWN"


class ScopeCompleteness(StrEnum):
    COMPLETE = "COMPLETE"
    INCOMPLETE = "INCOMPLETE"
    UNKNOWN = "UNKNOWN"


class PolicyPurpose(StrEnum):
    """Purpose-scoped rights used by ``data_usage_policies`` (DATA_MODEL §3).

    Each purpose is judged separately; an unconfirmed purpose is not implied
    allowed by another purpose's status. Values are storage-stable contract
    tokens (Korean gloss kept as documentation, not value text).
    """

    COLLECTION = "COLLECTION"  # 수집
    STORAGE = "STORAGE"  # 저장
    PROCESSING = "PROCESSING"  # 가공
    INTERNAL_ANALYSIS = "INTERNAL_ANALYSIS"  # 내부 분석
    SERVICE_DISPLAY = "SERVICE_DISPLAY"  # 서비스 표시
    EXTERNAL_AI_TRANSFER = "EXTERNAL_AI_TRANSFER"  # 외부 AI 전송
    REDISTRIBUTION = "REDISTRIBUTION"  # 재배포
    COMMERCIAL_USE = "COMMERCIAL_USE"  # 상업적 이용


class ObservationSource(StrEnum):
    """Where a place observation came from (recorded, not a rights verdict)."""

    OFFICIAL_API = "OFFICIAL_API"
    MERCHANT_SUBMISSION = "MERCHANT_SUBMISSION"
    MANUAL_REVIEW = "MANUAL_REVIEW"


class ErrorSeverity(StrEnum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


__all__ = [
    "CollectionPermissionStatus",
    "ContentClassification",
    "DataUseRights",
    "ErrorSeverity",
    "ExecutionStatus",
    "MonitorChangeType",
    "ObservationSource",
    "PolicyPurpose",
    "PromotionLifecycle",
    "PromotionScopeType",
    "PromotionValidationStatus",
    "PublicationBucket",
    "ScopeCompleteness",
    "SourceIdentityStatus",
    "StoreApplicabilityStatus",
]

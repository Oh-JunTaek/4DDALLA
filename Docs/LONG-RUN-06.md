# LONG-RUN-06 — 매장·행사 매칭 및 PublicationService 최초 구현

- 기준 브랜치: `develop`
- 시작 기준 HEAD: `50ce72d` (LONG-RUN-05 완료 커밋)
- 작업일: 2026-12-02
- 상태: PART A–D 구현 및 합성 통합 검증 완료. **단순 판정 엔진 구현이며, 실제 매장에 공개 상태로 저장하는 변경은 아직 수행하지 않았다.**

## 0. 요약

이번 작업은 LONG-RUN-05의 추출·검증 경로를 실제 운영 흐름에 끼우는 두 단계, 즉 `StorePromotionMatcher`와 `PublicationService`를 추가하고, 그 과정에서 드러난 이벤트 필드 증거·OCR 증빙·처리 권한의 누락을 보완한 것이다.

- `PromotionValidator`는 인용문 존재 여부만 보던 단계에서 **필드별 수치·품목 증거 검사**와 **후보-콘텐츠 버전 바인딩 검사**로 확장했다.
- OCR 결과는 이제 이미지 ID·이미지 해시·신뢰도·bbox를 보존하고, 공급자가 반환한 이미지와 실제 이미지와 불일치하면 폐기한다. 저신뢰 OCR은 명시적 미확인 필드로 남긴다.
- 모델/OCR 실행 전에 로컬/외부 실행 방식과 `PROCESSING`·`EXTERNAL_AI_TRANSFER` 목적을 분리 판정하는 `ProcessingPreflight`를 추가했다.
- `StorePromotionMatcher`는 내부 store ID와 명시적 포함·제외 표기만 사용해 `CONFIRMED`/`UNCERTAIN`/`EXCLUDED`를 결정한다. 상호명 유사도나 브랜드명 일치로 확정하지 않는다.
- `PublicationService`는 최종 공개 여부만 결정하며, 확정된 현재 유효 행사에 대해서만 raw OCR/모델 응답을 배제한 projection을 만든다.
- 두 엔진은 서로 독립적으로 구성했고, 공개 저장·전송은 수행하지 않았다. 실제 DB 스키마 변경도 현재 없다.

## 1. PART A — 추출·검증 필수 결함 수정

### A.1 필드별 증거 및 콘텐츠 동일성

`PromotionValidator`는 후보의 인용문이 콘텍스트에 존재하는지 확인하는 기존 동작을 유지하면서 다음을 추가했다.

- `EvidenceAnchor.field`로 특정 필드를 지목한 경우, 해당 필드가 알려진 필드인지 확인하고 추출된 값과 인용문 안의 숫자를 대조한다. 가격·수량·할인율 필드에서 값이 발견되면 `evidence.field_value_mismatch`로 검토 대기시킨다.
- `item.name` 앵커는 인용문에 실제 품목명이 나타날 때만 필드 근거로 인정한다. 단순 인용문 존재만으로 모든 필드를 자동 승인하지 않는다.
- 후보 ID·콘텐츠 버전·해시가 검증 대상 `ContentEvidence`와 다른 경우 `candidate.content_id_mismatch`, `candidate.content_version_mismatch`, `candidate.content_hash_mismatch`로 검토 대기시킨다.
- 검증 시작 시 `verify_content_integrity`를 다시 호출한다. 무결성 실패는 결과 자체를 폐기하지 않고 `evidence.integrity_failed` 검토 사유로 보존한다.
- 검증 결과에는 실제 판정된 `content_id`, `content_version`, `content_hash`를 기록해 결과 재사용을 감사할 수 있게 했다.

가격 계산 요건 그대로다. 정수 KRW만 사용하고, 정상가·행사가만으로 할인율을 역산하되 원문의 퍼센트 주장과 ±1%p를 초과하면 검토 대기시킨다.

### A.2 OCR 증빙, 실패, 저신뢰, 응답 형식

`OcrResult`는 다음을 보존한다.

- `image_id`와 선택적 `image_hash` — 실제 `ContentImage`와 대조하는 데 사용
- `fragments`의 `text`, `confidence`, `bbox` 또는 `polygon`
- `provider_*` 및 `model_*` 버전 메타데이터

`PromotionExtractor`는 OCR 결과를 다음처럼 처리한다.

- 결과가 다른 이미지의 것이거나 이미지 해시가 다르면 그 결과를 버리고 `extraction.ocr_image_mismatch` / `extraction.ocr_hash_mismatch` 이슈를 남긴다.
- 빈 결과와 OCR 공급자 예외는 별도 이슈로 분류한다. 텍스트 증거는 삭제하지 않는다.
- 기본적으로 신뢰도 `0.5` 미만 조각은 `ocr.low_confidence`를 `unresolved_fields`에 추가하고 `extraction.ocr_low_confidence` 이슈를 남긴다. 신뢰 구간은 `ocr_min_confidence` 인자로 조정할 수 있으나, 낮은 신뢰도를 자동 승인하지 않는다.
- OCR 결과와 별개로, 정규화 결과 텍스트가 하나도 남지 않으면 `extraction.normalized_content_empty`로 `FAILED` 처리한다. 이를 "할인 없음"으로 분류하지 않는다.
- 모델이 `ExtractionModelResponse`가 아닌 값을 반환하면 `extraction.model_response_invalid`로 `FAILED` 처리한다.

이 부분은 "OCR를 못 읽었다"와 "콘텐츠를 조사했으나 행사가 없었다"를 분리하기 위한 것이며, OCR 실패만으로 `NON_PROMOTION`을 실행하지 않는다.

### A.3 실행 권한과 멱등성

기존 `PROCESSING` 권한 검사는 유지한다. 추가적으로 다음을 도입했다.

```python
ProcessingExecutionMode = LOCAL | EXTERNAL
ProcessingPreflight.authorize(provider_id, execution_mode, purposes) -> issue code | None
```

- `GrantProcessingPreflight`는 `PROCESSING`이 없고, 외부 실행인데 `EXTERNAL_AI_TRANSFER`가 없으면 각각 거부한다.
- 두 권한은 서로 다른 목적이다. `PROCESSING`만으로 외부 모델 전송을 허용하지 않고, 반대로 외부 전송 권한만으로 모델 실행을 허용하지 않는다.
- 추출기 기본값은 모든 공급자를 내부 처리로 간주한다. 외부 실행을 선언하면 위 게이트를 통과해야 한다.
- OCR도 호출 전에 동일한 게이트를 통과한다.

ID 생성 로직은 기존 `extraction_idempotency_key`를 그대로 유지한다. `(content_id, content_hash, content_version, schema_version, extractor_version, model_id, model_version)`이 동일하면 반복 실행을 재처리로 식별할 수 있고, 모델·스키마 버전이 바뀌면 새 실행이 된다. 다만 이 키를 실제 DB의 UNIQUE 제약으로 강제하는 영속화는 이번 범위에서 구현하지 않았다. 설계 문서의 성능과 저장 계층 작업은 다음 단계다.

### A.4 제품 정책 정합성

현재 검증 정책은 다음과 같이 동작한다.

- 정상가 없이 행사가만 있으면 `pricing.normal_price_unresolved`로 `REVIEW_REQUIRED`가 되며, 할인율을 만들어 내지 않는다.
- `1+1`, `2+1`처럼 수량 기반인 혜택은 `free_quantity`로 증명하고, 수량이 불명확하면 `bundle.quantity_missing` 또는 `gift.quantity_missing`으로 검토 대기한다.
- 쿠폰은 자체 가격 계산이 없으면 검토 대기(`value.unquantified_coupon`)로 둔다.
- 기간의 시작 또는 종료가 없으면 `validation.period_ambiguous`로 검토 대기한다. `end_at <= start_at`은 별도 모순으로 처리한다.
- `VALIDATED`는 "공개 확인"이 아니라 "검증 계층의 통과"다. publication은 별도 서비스다.

## 2. PART B — StorePromotionMatcher

`app/promotion/matching.py` 신규. 핵심 계약은 다음과 같다.

- 입력은 검증된 `PromotionCandidate`와 `PromotionValidationResult`, `StoreIdentityEvidence`(내부 `store_id`, 선택적 brand·표시명·증빙), 명시적 포함 표기(`explicitly_included_labels`), 선택적 `ManualApplicabilityDecision`이다.
- 출력의 `status`는 `CONFIRMED | UNCERTAIN | EXCLUDED`이고, `reason_codes`, `evidence_refs`, 후보의 사용조건, 검토 필요 여부를 함께 내보낸다.
- 후보의 이벤트 기간·시간대·쿠폰 조건은 지점 **참여 판정**과 분리해 `conditions`와 `time_windows`로 전달한다. 이 값은 "이 매장이 지금 참여 중"이라는 판정이 아니다.

판정 규칙:

- 후보 생성 당시의 validation 결과에 다른 `candidate_id` 또는 `candidate_version`이 연결되어 있으면 `UNCERTAIN`이다. 확인되지 않은 검증을 재사용하지 않는다.
- `VALIDATED`가 아닌 후보도 `UNCERTAIN`이다. `REJECTED`도 확정하지 않는다.
- store identity가 검증되지 않은 경우도 확정하지 않는다.
- `ALL_STORES`와 `scope_complete=COMPLETE`는 CONFIRMED 후보가 된다. 반대로 `ALL_STORES`인데 완전성이 보장되지 않으면 확정하지 않는다.
- `ALL_EXCEPT`는 완전한 경우에도 해당 지점명이 제외 목록에 있으면 EXCLUDED, 없으면 CONFIRMED다. 제외 목록이 `INCOMPLETE`이면 매칭을 자동 완결하지 않으며 `UNCERTAIN`으로 둔다. 제외 목록 자체가 비어 있는 `ALL_EXCEPT`는 확정하지 않는다.
- `SELECTED_STORES`는 명시적 포함 표기가 해당 지점과 일치할 때만 CONFIRMED다. 단순히 목록에 없다는 사실은 EXCLUDED가 아니라 UNCERTAIN이다.
- `REGIONAL`은 지역 경계 정보가 이 계약의 입력이 아니므로 원칙적으로 UNCERTAIN이다. 명시적 포함 표기가 있으면 그 증거로 확정할 수 있다.
- `UNKNOWN` 스코프 역시 확정하지 않는다.
- 상호명은 검색·라벨 문자열 수준으로만 사용한다. 교집합은 정확히 정규화된 문자열(전각·공백 차이는 축소하는 정도)의 일치이고, 유사도 점수나 fuzzy match는 CONFIRMED의 근거가 아니다.
- 관리자 판정은 공식/구조 판정을 뒤집을 수 있다. `EXCLUDED` 수동 판정은 확정된 상태를 불확실하게 만들 수 있으나, 근거 없이 기존 CONFIRMED을 자동으로 취소하지는 않으며, `CONFIRMED` 수동 판정은 근거가 첨부될 때만 UNCERTAIN을 CONFIRMED로 승격한다. 그 외 상충은 `UNCERTAIN`으로 남긴다.
- `requires_review`는 `UNKNOWN` 상태가 아니라 `UNCERTAIN` 상태에서만 설정한다. 조사 완료된 `EXCLUDED`는 검토가 필요한 상태가 아니다.

이 모듈은 매장 행을 복제하거나 저장하지 않는다. 전국 공통 이벤트는 모든 매장에 물리적으로 복사한다는 정책 대신, 이 판정 결과를 지점별로 조회·캐시하는 방식을 전제한다.

## 3. PART C — PublicationService

`app/promotion/publication.py` 신규. 공개 판정 입력에는 다음 타입을 사용한다.

입력은 다음으로 구성한다.

- `PromotionCandidate`와 `PromotionValidationResult`
- `StoreApplicabilityResult`
- 실행 시점의 `PublicationContext`

`PublicationContext`에는 매장의 `store_id`/표시명/좌표/업종, `OPEN`/`CLOSED`/`UNKNOWN` 상태, `emergency_blocked`, `display_permission`(`GRANTED`/`NOT_GRANTED`/`REVOKED`)과 선택적 만료 시각, 취소 여부, 기간 미확정 행사에 대한 명시적 승인 여부, 재검증 필요 여부가 들어 있다. 현재의 시점은 방법 인자 `now`로 주입하며, timezone-naive 값은 거부한다.

출력 버킷은 다음 우선순위로 계산한다.

- `HIDDEN`: 후보/검증 revision 불일치, 검증이 `VALIDATED`가 아님, 적용이 `EXCLUDED`임, 다른 매장의 판정을 연결한 경우, 폐업·중단, 긴급 차단, 취소, 표시 권한 없음/철회/만료, 종료 시각 도달.
- `UPCOMING_LIST`: 시작 시각이 현재보다 미래인 경우. 가격이나 현재 이용 가능성을 표시하지 않는 별도 미래 목록으로 둔다.
- `UNCERTAIN_LIST`: 적용 여부가 `UNCERTAIN`, 일방적인 기간 경계(상단만 또는 미래만 존재), 재검증 필요, 또는 관리자가 승인하지 않은 완전한 기간 미정 행사.
- `CONFIRMED_LIST`: 위의 차단/보류 조건을 모두 통과하고, 검증과 적용이 확정된 현재 유효한 행사.

기간 미정 전체(`start_at`과 `end_at`이 모두 없음)는 제품 정책상 운영자 승인 없이 확정하지 않는다. `PublicationContext.period_unknown_approved`가 명시적으로 True인 경우에만 현재 확정으로 진행할 수 있다. 이는 임의의 "기간 무제한"을 만들기 위한 것이 아니라, 제품 정책의 검수·승인 조건을 입력 계약에 드러낸 것이다.

`CONFIRMED_LIST`인 경우에만 `PublicDiscountProjection`을 만든다. 이 projection은 다음을 포함한다.

- 매장 내부 ID, 표시명, 좌표, 업종
- 행사 stable ID, 제목, 상품/메뉴 라인과 각 라인의 혜택 유형
- 검증된 가격과, 모든 라인이 동일한 가격 쌍을 가질 때만 공통 정상가/행사가
- 정수로 계산한 할인 금액과 내림 할인율(원문 퍼센트를 믿지 않고 가격에 재계산한 값)
- 행사 기간, 상태, 조건, 시간대, 공식 source URL, 검증 시각, 적용 판정 상태

**공개하지 않는 것:** OCR 원문 텍스트, 프롬프트/모델 응답 원문, 모델 ID/버전(HANDOFF/진단용이 아니라면), `issues`, `unresolved_fields`, 관리자 메모·수동 판정 근거의 본문, 비공개 내부 정책 식별자. 내부 `evidence_refs` 역시 projection에 포함하지 않는다. 표시에서 제외된 값(특히 정상가 미확인)은 `None`으로 남겨 0이나 추정치로 바꾸지 않는다.

투영의 각 라인은 `list_price_krw`, `sale_price_krw`로 직접 표현되며, 가격이 없는 항목을 억지로 0으로 채우지 않는다. 공통 할인율과 공통 할인 금액은 모든 라인이 동일한 가격 쌍을 가질 때만 표시한다.

### C.x 결정 경계

- “검증됨”과 “현재 이용 가능”은 동일하지 않다는 원칙은 그대로다. 검증은 `VALIDATED`에 도달해도 영업 중 여부나 쿠폰 보유를 의미하지 않는다.
- 조건이 있는 경우 조건 문자열을 projection에 그대로 넣는다. “조건이 있다”는 이유로 숨기지 않는 것이 원칙이며, 조건을 해결한 것으로 가정하지 않는다.
- 관리자 차단/종료/조건 변경은 기존 캐시를 즉시 무효화해야 한다. 이 판정은 상태를 저장하지 않으므로, 호출자가 `PublicationService`의 결과를 publication record로 저장할 때 해당 시점을 변경 시점으로 기록해야 한다.
- 현재 이 모듈은 순수 판정 함수이며, 공개 API와 직접 연결되지 않는다.

## 4. PART D — 7개 엔진 통합

`tests/test_promotion_engine_pipeline.py`에서 다음 경로를 하나의 테스트로 실행했다.
- `ContentEvidence` (합성 콘텐츠) → `PromotionExtractor` → `ContentEvidence` 재검증 → `PromotionValidator` → `StorePromotionMatcher` → `PublicationService`
- 이 범위는 저장소 및 적용 로직에서 이전 7개 엔진의 합성을 현실화하는 단계이며, DB/HTTP/외부 AI는 사용하지 않는다.
- `tests/test_source_pipeline_integration.py`는 별도 라이브 계층 조합으로 앞서 통합 경로를 검증하지만, 이 테스트에서는 실제 저장소나 실제 할인 실행을 변경하지 않는다.
- `PromotionValidator.test_candidate_bound_to_one_version_cannot_be_validated_against_another` 케이스는 동일 콘텐츠의 다른 버전으로 후보를 검증해도 `REVIEW_REQUIRED`가 유지되는지 확인한다.

추가 통합 안전장치:
- 공개 projection에서 `unresolved_fields`와 `checks`는 API에 나타나지 않는다.
- 매장 실제 데이터와 이벤트를 연결하는 저장 코드는 없다. 테스트는 모두 합성 `UUID`와 합성 콘텐츠를 사용한다.
- 공개 endpoint를 추가하지 않는다.

## 5. 검증

- DB-free 스위트: `463 passed, 29 skipped, 실패 0`
- 실제 PostgreSQL 포함 전체 suite: `490 passed, 2 skipped, 실패 0`
- Ruff: `app`, `tests`, `scripts` 전체 통과
- 포맷: 신규/변경 Python 파일에 대한 `ruff format --check` 통과
- 영속성: 새 Alembic revision, DDL, ORM 변경 없음

## 6. Persistence design

영속화 설계는 새 문서 `Docs/LONG-RUN-06-publication-persistence.md`에 두었다. 이 문서는 현재 Alembic 상태(001~005)와 별도의 **추가 제안**이며, 실제 마이그레이션이나 스키마 변경은 아니다. 핵심 신규 기록은 `promotion_revisions`, `validation_results`, `store_promotions`(current 판정), `publication_records`이고, 기존 `promotion_evidence`와 `promotions` 참조는 `ContentEvidence`를 포함하지 않는 별도 정규화 테이블로 유지한다. 구현 후 물리 선택은 별도 승인 대상이다.
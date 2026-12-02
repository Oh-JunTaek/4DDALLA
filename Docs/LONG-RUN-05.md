# 4 DDALLA — LONG-RUN-05 진행 관리 (2026-12-02)

- 기준 브랜치: `develop`
- 기준 HEAD: `b3d44be` (`LONG-RUN-04` 종료 지점)
- 성격: 이번 업무의 구현·검증 기록. 제품 정책·공급자 선택·실제 모델 비용은 사용자의 결정 사항으로 남긴다.
- 원칙: 실제 모델/OCR/LLM 공급자나 외부 사이트에 접근은 수행하지 않는다. 영수증·주소·매장 원문은 문서의 테스트 데이터로도 사용하지 않는다; 모든 테스트 입력은 이미 합성이다.

## PART 상태

| PART | 목표 | 완료 상태 |
|---|---|---|
| A | 콘텐츠 증빙 계약, 영속화 설계, 검색 전 권한 게이트 | 완료 (설계만; 마이그레이션 미적용) |
| B | `PromotionExtractor` 최초 구현과 교체 가능한 내부 인터페이스 | 완료 (합성 모델만 사용) |
| C | `PromotionValidator` 최초 구현 | 완료 |
| D | 합성 통합 검증 및 OCR·LLM 연결 준비 | 완료 (실제 호출 없음) |

## PART A — 콘텐츠 증빙과 사전 권한 검사

### A.1 콘텐츠 증빙 계약과 해시 무결성

`app/promotion/content.py`를 추가해 현재 `ContentVersionRef`의 해시 정보만으로는
복원할 수 없는 실제 추출 대상의 경계를 내부 형식으로 정의했다.

- `ContentEvidence`는 `content_id`·`version_number`, `source_id`, `store_id`/
  `brand_id`, URL, `content_hash`, `observed_at`, `blocks`, `images`를 담는다.
- `ContentBlock`은 HTML/텍스트 블록과 불변 `block_id`를, `ContentImage`는 이미지 ID와
  SHA-256·MIME·원본 크기 정보를 제공한다. 이미지 바이너리는 저장하지 않는다.
- `ContentAccessGrant`는 공식성(`SourceIdentityStatus`)·수집 권한
  (`CollectionPermissionStatus`)·허용 목적(`PolicyPurpose`)을 함께 보존한다. 이는
  “공식성 있는 채널”과 “합법적으로 수집 가능한 채널”이 별개라는 `AGENTS.md`
  §5.2를 그대로 반영한다.
- `verify_content_integrity()`는 정규화된 텍스트 블록과 자산 해시를 SHA-256으로
  다시 계산한다. 기존 `SourceMonitor`의 단일 텍스트 본문 해시와 정확히 일치하므로
  `ContentVersionRef.content_hash`에서 별도 변환 없이 이어질 수 있다. 실패한 정밀한
  검증은 예외(`ContentIntegrityError`)로 분리된다.
- `ContentRepository` 프로토콜과 `InMemoryContentRepository`가 이 계약을 실제
  파일 시스템 없이 주입 가능하게 만든다. 첫 구현은 파일·DB를 읽지 않으며, 이후 단계에서
  같은 프로토콜의 구현만 교체할 수 있다.

### A.2 영속화 설계

`Docs/LONG-RUN-05-content-evidence-persistence.md`에 물리 설계와 마이그레이션 초안을
작성했다. 이 문서는 설계만이며 새 Alembic revision, DDL, ORM 매핑은 만들지 않았다.
문서의 핵심 제안은 다음과 같다.

- `content_versions`는 변경 불가능한 해시·버전 앵커로 유지하고, 처리 권한 이력은
  별도의 append-only `content_access_events`(제안명)로 분리해 재수집이 아닌 새 권한
  이벤트로 기록한다.
- `extraction_runs`의 멱등성 키를 `(content_hash, content version, schema,
  extractor version, model_id, model_version)`으로 고정하고, 모델 교체는 새 실행
  레코드로 보존한다.
- `extraction_candidates`는 run에 종속된 후보 페이로드/핑거프린트를 저장하며,
  검증·배포 결과와 분리한다.
- `promotion_evidence`는 블록 ID와 이미지 좌표에 안전하고, 기존 `DATA_MODEL.md`의
  계약을 유지한다.

동일 콘텐츠 반복 실행과 재시작 복구는 “이미 완료된 실행은 재사용하되 새 모델 실행은
덮어쓰지 않는다”는 원칙으로 기술했다. 권한 철회·보존기간은 append-only 감사 행과
콘텐츠 참조의 수명으로 분리했으며, 이번 구현 범위를 넘는 삭제 정책은 UNKNOWN으로
남겼다. `DATA_MODEL.md`의 기존 논리 엔티티와 충돌하지 않는다.

### A.3 SourceDiscovery 사전 권한 게이트

`app/discovery/permission_gate.py`의 `SearchPermissionGate` 프로토콜과
`PolicySearchPermissionGate` 추가 어댑터를 추가했다. `SourceDiscovery`는 공급자
호출 *전에* 게이트를 조회해 거부된 공급자에 대해서는 엔드포인트에 한 번도 연결하지
않는다. 거부는 `source.search_permission_denied` 이슈로 기록되며, 모든 공급자가 거부된 경우
`RESTRICTED`, 일부만 거부된 경우 `PARTIAL`이 된다. `source.search_permission_denied`는 기존
후보 수준의 `source.permission_not_allowed`와 분리된 코드다.

`PolicySearchPermissionGate`는 기존 `resolve_provider_purpose`를 재사용하여 공급자
등록 상태와 적용 범위를 함께 검사한 뒤 `PolicyPurpose.COLLECTION`의 명시적 허가만
확인한다. 따라서 “공급자 행이 없다 / “비활성이다 / “정책 목적이 없다”는 모두 “불가”이며, 명시적 허용을 유추하지 않는다. 실제 DB 연결에까지는 가지 않았고, 기존
`tests/test_source_discovery.py`의 합성 게이트 및 `test_source_monitor.py`의 게이트가
그 경계를 유지한다.

## PART B — PromotionExtractor

### B.1 내부 스키마와 추출 흐름

`app/promotion/contracts.py`에는 엔진 계약을 추가했다.

- `ExtractedItem`: 상품/메뉴명, 혜택 유형(`DISCOUNT`/`BUNDLE`/`GIFT`/`COUPON`),
  정상가/행가(음수 불가 KRW 정수), 구매 수량/증정 수량, 모델이 표시한 선택적
  할인율, 항목별 미확인 필드.
- `PromotionCandidateDraft`: 후보 제목, 기간(`start_at`/`end_at`), 시간대, 이벤트
  조건, 지점 범위, 제외 지점명, 범위 완전성, 미해결 필드, 근거 앵커.
- `PromotionCandidate`: 후보는 엔진이 UUID를 부여하며, 모델은 그 ID를 날조할 수 없다.
- `PromotionExtractionResult`: 모델/추출기/스키마 버전, 콘텐츠 분류, 0개 이상의
  후보, 미해결 필드를 포함한다. `content_hash`는 콘텐츠 증거와 연결되며,
  `execution_status`는 이 결과의 실행 상태(채움/차단 실패)를 구분한다.

구현은 다음과 같다.

1. `ContentRepository`에서 `ContentEvidence`를 가져온다.
2. `SourceIdentityStatus.VERIFIED`, `CollectionPermissionStatus.ALLOWED`,
   `PROCESSING` 권한을 모두 확인한다. 하나라도 빠지면 모델 호출 없이 `RESTRICTED`다.
3. `verify_content_integrity`를 호출한다. 위변조된 내용은 `FAILED`이며 추천하지 않는다.
4. HTML은 `normalize_html`, 일반 텍스트는 `normalize_text`로 정규화한 뒤
   `ExtractionSegment`를 만든다.
5. OCR이 있으면 이미지별로 `OcrProvider.recognize`를 호출하고, 각 조각을 (검증
   되지는 않은) 추가 단서로 모델 요청에 첨부한다. OCR 실패는 `extraction.ocr_unavailable`
   로 기록되지만 텍스트 증거는 보존한다.
6. 구조화 모델은 `StructuredExtractionModel.extract(request)`를 한 번만 호출한다.
   실제 모델 호출은 현재 구현에 없으며, `ScriptedExtractionModel`은 테스트용 결정적
   구현이다.
7. 반환된 후보 초안은 엔진이 UUID를 부여하고, 완전히 동일한 후보는 내부적으로
   하나로 접는다. 따라서 한 응답의 단순 중복이 여러 후보로 확장되지 않는다.

### B.2 교체 가능한 인터페이스

- `TextExtractor` — HTML 정규화와 일반 텍스트 정규화를 분리한다.
- `OcrProvider` — `ContentImage`를 받고 `OcrResult`를 반환한다. `OcrResult`는
  `image_id`를 포함하고, `OcrFragment`는 `bbox` 또는 `polygon` 그리고 `confidence`
  (0–1)를 명시한다. 따라서 이미지 참조·좌표·인식 신뢰도가 모두 계약에 남는다.
- `StructuredExtractionModel` — `ExtractionModelRequest`를 `ExtractionModelResponse`로
  변환한다. 요청에는 캔온 해시, 정규화 세그먼트, 이미지 ID만 포함되며, 취득한 콘텐츠
  바이너리를 포함하지 않는다.
- `ScriptedExtractionModel`, `ScriptedOcrProvider` — 실제 모델/OCR이 없어도 핵심 상태를
  검증하는 합성 공급자다. 이 이름은 구현을 바꾸는 확장점이 아니라 테스트용 경계를 뜻한다. 여기에는 네트워크 클라이언트나 파일 리더가 없다.

### B.3 제품 정책을 반영한 합성 사례

- 정상가와 행사가가 함께 있는 경우 → `DISCOUNT` 후보, 정수 가격 보존.
- 행사가만 있는 경우 → 후보 생성, 정상가/할인율은 계산하지 않음.
- 정액/정률할인 → 가격 차이와 모델 주장은 `claimed_discount_percent`에만 보관하고,
  검증 단계에서 재계산한다. 정률 주장을 임의로 신뢰하지 않는다.
- 1+1/2+1/증정 → `BUNDLE`/`GIFT`, `purchase_quantity`·`free_quantity`로 표현.
  `GIFT`는 별도 `kind`로 남는다.
- 쿠폰/결제 조건/시간대 → `conditions`/`time_windows`에 원문 문구를 저장한다.
- 기간 미정/연도 누락 → 날짜 필드는 비어 있을 수 있고, `unresolved_fields`로
  표시한다. 임의로 오늘 날짜를 채우지 않는다.
- 일부 지점 제외 → `scope_type=EXCLUDED`와 `excluded_store_labels`/완전성 플래그로
  나눈다. 완전하지 않은 제외는 `INCOMPLETE`로 보존된다.
- 한 게시물에서 여러 후보 → `candidates` 목록에 서로 다른 초안으로 수용된다.
- 할인 없는 일반 글 → 후보 0건은 유효한 `SUCCESS` 결과이며 `FAILED`와 구분된다.
- 판독 불가능한 이미지 → 비용 없이 텍스트 경로만 남고, OCR 오류 이슈가 기록된다.

### B.4 멱등성

`extraction_idempotency_key()`가 콘텐츠 ID/해시/버전, 스키마·추출기 모델 버전을
하나의 튜플로 묶는다. 동일 하이브리드가 반복되면 같은 키로 식별되며, 모델/스키마
버전이 바뀌면 새로운 키가 된다. 실제 후보 중복은 단일 응답 내 `_build_candidates`가
처리하고, 영속 레이어에서 이 키에 UNIQUE 제약을 거는 설계는 A.2에 별도로 남겼다.
이번 구현에는 모델 교체를 자동으로 덮어쓰는 동작이 없으며, 두 결과를 겹칠 때
이전 결과의 필드를 보존하기 위한 별도 런타임 저장소도 만들지 않는다.

## PART C — PromotionValidator

`app/promotion/validation.py`는 후보와 하나의 콘텐츠 증거 버전을 받아 결정적
결과(`VALIDATED`, `REVIEW_REQUIRED`, `REJECTED`)를 반환한다.

검증 항목:

- 공식성/수집 권한/처리 목적 — 하나라도 불충분하면 `REVIEW_REQUIRED`이다.
- 실제 혜택 존재 — 무료 수량 또는 `정상가 > 행사가`가 확인되어야 한다. 정상가 없이
  행사가만 있는 경우는 프로모션으로 표시할 수 있지만 “정률 계산 불가”로 검수
  대상이다.
- 가격 정합성 — 정수 KRW만 사용하며, 할인율 주장은 정수 퍼센트로 비교한다. 허용
  오차 ±1%p는 실제 판독 오차를 반영하되, 지나치게 큰 불일치는 후보를 거부하지 않고
  검수를 요구한다.
- 기간 — 시작/종료가 모두 없거나 한 쪽이 불명확하면 `REVIEW_REQUIRED`; 종료가 시작보다
  앞서는 명백한 모순도 자동 REJECT가 아니라 전처리/검수 대상이다. 이는 `P-005`의
  “기간 미정은 운영자 검수 후 공개”와 일치하며, 실제 “모순”을 기계적으로 폐기하지 않는다.
- 조건/제외 지점 — exclusion이 `INCOMPLETE`이면 `보고`로 유지하고, “이름이 없다”를
  “제외 없다”로 해석하지 않는다. 온라인/오프라인·쿠폰 조건도 후속 서비스가 아닌
  후보의 `conditions`로 보존된다.
- 증빙 — 각 근거 앵커는 블록 ID와 인용문을 가지며, 정규화된 원문에서 문구를 찾을
  수 있다. 인용이 없는 후보는 봉인하지 않고 검수로 보내며, 이미지 앵커는 OCR 텍스트가
  없다는 이유로 별도 `REVIEW_REQUIRED`가 된다.

Assert 시 “유효성 검증 성공”은 `PromotionValidationResult.status`만 반환하며,
`PublicationBucket`/배포/특정 매장 확정과는 연결하지 않는다. `VALIDATED`도
공개 승인은 아니다.

## PART D — 합성 통합과 모델 연결 준비

### D.1 StoreDiscovery부터 검증까지의 경로

`tests/test_source_pipeline_integration.py`에 새 준-합성 경로를 추가했다. 기존
저장소 서비스가 생성한 `StoreView`에서 시작해 `SourceDiscovery` → `SourceMonitor`
(검증/허용 게이트) → `ContentEvidence` → `PromotionExtractor` → `PromotionValidator`
의 순서로 실행한다. 각 단계는 이전 단계의 허가 상태를 넘겨받지 않고 다시 확인하며,
모니터 게이트가 거부한 후보에는 추출기를 호출하지 않는다. 통합 테스트는 콘텐츠
해시가 모니터의 `extraction_ref.content_hash`와 정확히 일치하는지 확인한 뒤, 실제
후보를 하나 생성하고 검증한다. 이 테스트의 행사는 유효한 합성 테이며 실제 매장
정보를 담지 않는다.

### D.2 실제 OCR·LLM 연결 준비

`Docs/OPEN-005-search-provider.md`와 별개로, `Docs/LONG-RUN-05-ocr-llm-evaluation.md`에
평가 기준과 후보군을 정리했다. 실제 설치·모델 선택·벤치마크는 이 티켓에 포함하지
않았으므로 수치 주장은 하지 않는다. 기준은 아래와 같다.

- 한국어 및 가격/숫자 인식 (동전·만원 단위, “원” 표기)
- 작은 행사 조건/제외 문구의 OCR 신뢰도
- 구조화 JSON 출력의 스키마 준수 및 결재 가능성
- 로컬 PC에서의 실행 가능성과 지연
- 비용/무료 범위와 상업적 이용 권리
- 사용자 데이터의 외부 전송 여부

OCR 후보는 Tesseract, PaddleOCR 계열을 포함한 기존 공백을 검토하고, 구조화 모델은
로컬 LLM과 K-EXAONE 계열을 모두 검토 대상으로 남긴다. 이 문서의 평가는 실제
우선순위 결정이 아니라, 합성 샘플로 ISO/사전 약속을 만들기 전의 체크리스트다.

## 검증 요약

- Python: `.venv\Scripts\python.exe -m pytest -q` — **430 passed, 29 skipped**, 실패 0
- Postgres 통합: `run_db_tests.py` (라이브 `DATABASE_URL` 주입) — **457 passed, 2 skipped**, 실패 0
- 관련 라이브 테스트: `tests/test_source_pipeline_integration.py`와 `test_store_storage`의 라이브 계층을 포함한 전체 통합 통과.
- Ruff: `.venv\Scripts\ruff.exe check app tests scripts` — All checks passed
- 포맷: 변경 파일 대상 `ruff format --check` 통과
- Alembic: 이 티켓에서 새 revision/스키마/ORM 변경 없음. `Docs/LONG-RUN-05-content-evidence-persistence.md`는 설계 문서로만 남아 있다.
- 실제 네트워크/OCR/LLM: 호출하지 않음. `Scripted*` 공급자는 테스트용이며, 실제 외부 공급자 호출·다운로드·인증 정보 수집은 하지 않았다.

## 보안·데이터 경계

- 실제 매장명·주소·외부 식별자는 테스트 픽스처, 로그, 이 문서에 사용하지 않았다.
- 테스트의 콘텐츠와 가맹점은 모두 합성이며, SyntheticCafe와 달리 `examples`/`URL`만 쓴다.
- `ContentEvidence`는 원문을 새로 수집하지 않는다; `ContentRepository` 구현은 주입된 객체만 읽는다.
- 새로운 Alembic/DR은 만들지 않았다. (권한 정책/모델 선택 데이터의 실제 호출은 이번 범위 외이다.)
- 검증되지 않은 출처는 `VALIDATED`가 될 수 없고, 출처가 불분명한 상태에서 추출기는 애초에
  발동하지 않는다.

## 남은 결정

- 실제 검색 공급자/OCR/LLM 선택과 승인(PART B·D의 후속).
- 새 Alembic 마이그레이션 및 영속 스키마의 승인(문서 초안만 존재).
- `ContentEvidence`의 물리적 저장 위치·보존기간 확정.
- 모델 응답의 “가격/날짜/매장” 일관성에 대한 정량 평가 기준의 최종 확정.

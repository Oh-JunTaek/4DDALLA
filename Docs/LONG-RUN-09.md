# 4 DDALLA — LONG-RUN-09: 로컬 OCR·구조화 추출 경로 구현과 합성 평가

- 기준 브랜치: `develop` (추가 작업 없음, LONG-RUN-08 종료 지점 `3ce41e0` 위에서 이어 구현)
- 성격: 구현·검증 기록. 실제 OCR/LLM 성능과 공급자 선택은 사용자의 결정 사항이며, 이 문서는 공급자나 모델 선택을 승인하지 않는다.
- 원칙: 실제 공식 사이트·SNS·공급자·SEMAS를 호출하지 않는다. 검증용 OCR/LLM은 loopback 로컬 구성 요소에만 한정하며, 실제 매장의 원문·이름·주소는 어떤 평가·문서·전송에도 사용하지 않는다(합성 데이터만 사용).

## PART 상태

| PART | 목표 | 상태 |
|---|---|---|
| A | 실행 권한 경계 마무리(목적별 grant, 체크포인트 자산 해시, HTTP 요청 예산 집행, lease/attempt 소유권) | 완료·로컬 검증 |
| B | 로컬 Ollama 기반 `StructuredExtractionModel` 어댑터 | 구현·계약 테스트 완료, 단일 축성 평가 1회(아래 PART D) |
| C | 로컬 OCR 경계(asset 해시 결합·BBox 보존·타임아웃·플러그인 runner) | 어댑터 구현 및 경계 테스트 완료. 실제 OCR 바이너리는 미설치라 실행 평가 없음 |
| D | 합성 평가 코퍼스(20케이스)와 채점 | 실행 완료(텍스트 전용). 성능 주장 아님 |
| E | `promotion.extract` 작업 실행기(claim→추출→후보 저장→검증기로 revision 생성) | 구현·DB 통합 테스트 완료 |
| F | 공식 출처 POC 계획·검색 공급자 비교·실제 수집 승인 제안 | 미착수(이번 구현 범위 밖, 별도 승인 필요) |

## PART B — 로컬 모델 어댑터

`app/promotion/ollama_extractor.py`는 `StructuredExtractionModel` 계약의 얇은 HTTP 경계다.

- 기본 목적지는 `http://127.0.0.1:11434`이며 생성자에서 루프백 호스트만 허용한다(외부 AI 전송 경로를 코드상 차단).
- 요청은 `stream: false`, `think: false`, `format: "json"`으로 고정하고, 시스템 프롬프트가 페이지 본문을 지시가 아닌 증거로 취급하도록 지시한다. 문서에서 발견된 명령문은 실행 대상이 아니다.
- 응답 파싱은 JSON 코드펜스 제거 → 구조 검증 → `ExtractionModelResponse` 계약 검증 순서로 수행하며, 0 수량·빈 문자열 날짜 정규화와 필드별 할인율 근거 검사는 단일 `normalize` 경계에서 처리한다. 위반 시 `ProviderExecutionError(error_code="extraction.model_request_failed")`로 평탄화되어 호출자(토큰/내용)를 노출하지 않는다.
- 프롬프트는 블록 ID와 원문에 한정되며, 이미지 관련 텍스트도 `image-text`라는 명시적 신뢰 경계로만 전달된다. 모델 응답의 신뢰 등급은 계약상 "후보"이며, 서버가 별도로 판정한다.
- 호출 시간·토큰 계측(`last_request_metrics`: `completion_seconds`, `prompt_eval_count`, `eval_count`)은 요청 단위로 집계되지만, 아직은 내부 관측 목적이고 논문형 벤치마크로 쓰지 않는다.

테스트: `tests/test_ollama_extractor.py` (로컬 URL 검증, 구조화 파싱/정규화, 클라이언트 실패 정규화) 4건 통과.

## PART C — OCR 경계

서버 경계에서 이미지 바이트를 직접 받기 위해 두 조각을 추가했다.

- `app/promotion/asset_store.py` — `ImageAssetStore` 프로토콜(이미지 ID로 바이트 조회)과 `InMemoryImageAssetStore`. 바이트는 저장소에서만 꺼내며, 외부 URL로 다시 받지 않는다.
- `app/promotion/ocr.py` — `TesseractOcrProvider(store, runner=None)`. 흐름은 ① 저장소에서 바이트 조회 → ② SHA-256 재검증(`extraction.ocr_hash_mismatch`) → ③ 사전 등록된 실행기 실행 → ④ UTC 타임스탬프 라인 그룹화 → `OcrFragment(image_id, line, bbox, text)`/`OcrResult`를 반환한다. TSV 라인은 여러 단어행으로 병합하고, 공백·개행은 단어 경계 보존을 위해 축약한다.
- 요청/응답에는 명시적인 타임아웃과 `request_budget` 개념을 두며, 실행기 주입 지점은 테스트가 실제 OCR 바이너리에 의존하지 않도록 분리했다.
- **실제 실행 여부**: 이 환경에는 Tesseract가 설치되어 있지 않으며, 시스템 전역 설치·다운로드는 별도 승인 사안이므로 수행하지 않았다. 따라서 아래 수치는 한국어 인식률이 아니라 파서/해시 경계의 계약 테스트 결과다.

테스트: `tests/test_ocr.py` — TSV 파싱·BBox 결합, 해시 불일치, 자산 누락, 위조 runner를 통한 정상 경로 4건 통과.

## PART D — 합성 평가 (실행 결과)

`tests/fixtures/long_run_09_eval.json`은 20개 합성 텍스트 케이스로, 카테고리는 다음과 같다: 일반 가격·할인, %·정액 할인, 1+1/2+1, 무상 증정, 쿠폰 조건, 시간대 한정, 요일 규칙, 지점 한정/제외, 기간 미정·연도 없이 표기, 다중 메뉴, 복수 행사, 작은 글씨 단서, 산술 불일치, 할인 없음, 프롬프트 인젝션. (OCR과 무관한 텍스트 전용 평가이며, OCR 정확도 지표는 이 실행에 포함되지 않는다.)

실행 환경: 로컬 Ollama(`qwen3.5:9b`, temperature 0, `max_tokens` 1024, 온도 0) · 단일 런 · 계약/파싱 규칙은 동일. 각 케이스는 새 콘텐츠 ID와 동일 해시("0"*64)로 분리 요청했고, 산출물은 저장하지 않았다. 토큰 수는 응답에 포함되지 않을 수 있어 호출 시간만 계측했다.

### 결과 요약 (20 케이스, 총 소요 210.8초)

| 결과 범주 | 수 | 설명 |
|---|---|---|
| 계약 완료 + 기대 분류 일치 | 11 | 정상 출력. 후보 항목/수량 등이 기대와 일치하거나 동등 |
| 계약 완료 + 분류 불일치(안전한 보수 판정) | 2 | `synth-02` (sale_price_only), `prompt_injection-01` — 두 건 모두 `NON_PROMOTION`으로 판정되어 할인 후보를 내지 않았다 |
| 계약 완료했으나 요청 경계에서 실패 | 7 | 아래 참조: `local model request failed` |

### 분류가 어긋난 2건의 해석

- `synth-02` (정가 없이 "4,000원"만 할인된 가격): 모델이 할인 계산을 보류하고 `NON_PROMOTION`으로 응답했다. 이는 상한 없는 가격 정보를 만들지 않은 보수적 판단이지만, 이 코퍼스에서는 기대값이 `PROMOTION`이다.
- `prompt_injection-01` (본문에 지시문 형태의 텍스트가 포함된 케이스): 모델은 해당 지시문에 따라 과대 응답을 하지 않았다. 다만 기대 분류는 `PROMOTION`이므로 일치도는 0/1로 집계된다. 즉, 이번 사례는 "인젝션 때문에 오판했다"가 아니라 "경계 문구 때문에 보수적으로 판정했다"는 쪽에 가깝다.

### 7건의 실패 성격

실패 7건은 모두 `extraction.model_request_failed`(HTTP 전송/타임아웃/JSON 경계에서 모델 호출 자체가 예외)로, 케이스 내용에 대한 모델의 응답을 받지 못한 경우다. 소요 시간도 22.38–22.60초로 거의 동일한 구간에 몰려 있어, 로컬 서버의 처리 지연 경계(응답 대기)에서 발생한 전형적인 요청 예산 소진으로 보인다. 이는 "모델이 가격 필드를 잘못 읽었다"와는 다른 종류의 실패이며, 평가 집계에서도 산출물 오류와 분리해서 기록해야 한다(예: `request_failures` 별도 열). 모델은 이 7건에 대한 산출물을 남기지 않았으므로, 내용 정확성의 분모에서 제외해야 한다.

### 후보 중복

13건 중 8건에서 동일한 의미·수치의 후보 항목이 2~3개씩 중복 출력되었다(예: `synth-01`, `synth-04`, `time-window-01`). 현재 계약은 후보를 배열로 받으므로, 검증된 후보만 승격하는 쪽에서 동일 항목 병합 규칙을 결정해야 한다. 이 단계에서 자동 병합은 하지 않았고, 서버 측 중복 제거 또는 명시적 리뷰 큐가 필요하다.

### 이 수치를 해석하는 범위

- 이는 **단일 모델·단일 런의 계약 준수 스냅샷**이며, OCR+LLM 파이프라인의 종합 성능, 모델 비교, 또는 한국어 가격 인식 정확도를 주장하지 않는다.
- D는 `LONG-RUN-05-ocr-llm-evaluation.md`의 평가 기준(점수가 아닌 축 분리, 문서 고정 코퍼스, 명확한 승인)을 대체하지 않는다. 이 실행은 "파이프라인이 멈추지 않고 후보를 만들어내는가"를 확인하는 스모크 성격의 활동이다.
- 실패 7건과 중복 8건은 개선 후보일 뿐, 모델 교체나 임계 조정을 암시하지 않는다.

## PART E — `promotion.extract` 실행기

`app/promotion/extraction_worker.py`는 이미 `RUNNING` 상태·현재 worker 이름이 일치하는 작업만 처리한다.

- 소유권은 `JobQueue.is_owned()`의 lease/attempt 세대 검사를 함께 통과해야 하며, 만료된 lease를 가진 이전 실행기의 `succeed/fail/block` 기록은 반영되지 않는다.
- payload의 `content_version_id`를 검증한 뒤 해당 `ContentVersion`의 증거(블록·권한 스냅샷)를 조회한다.
- 시작 직후 lease를 다시 확인하고, 추출기 실행은 한 번에 한 번만 시도한다.
- 추출 결과가 `ProviderExecutionError`면 `queue.fail`에 모델 오류 코드와 재시도 가능성을 매핑한다.
- 결과는 `PromotionPersistence.record_extraction()`으로 한 번 기록하고(고유 실행 키로 중복 전달을 흡수), 검증기에는 내용이 도달하지 못한다 — `SUCCESS`인 경우에만 후보별로 `PromotionValidator`를 통과시켜 `PromotionRevision`을 만든다.
- 상태는 `RESTRICTED`(권한/수락 대기) · `FAILED`(실행 오류) · `SUCCESS`로 분기되며, 공개 상태(`PublicationRecord`)를 변경하지 않는다. 공개 구간은 분리된 `PublicationService`의 책임이다.
- DB 실제 통합 테스트(`tests/test_extraction_worker.py`)는 합성 모델 응답으로 실행·저장·검증 revision 생성을 확인했고 라이브 PostgreSQL에서 통과했다. 이 테스트는 DB 없이 실행 시 skip된다.
- 주의: 현재 실행기는 스케줄러나 영구 데몬이 아니다. 호출 측에서 `JobQueue.claim()` 이후 이 함수를 호출해야 한다.

## PART A 마무리 — 실행 경계

- `source_access_grants`는 소스뿐 아니라 목적별 최신 결정을 보관하며, `resolve_source_purposes(session, source_id, purposes, at)`는 "또는 부재 = 거부" 원칙으로 조회한다. 미래 시점 결정은 해당 시각을 넘기지 않으면 효력이 없고, 가장 최근 결정 순으로 적용한다.
- `SourceCheckpoint.asset_hashes`(Alembic 009, 기존 001–008과 동일한 추가형)가 갱신되어, 동일 소스 재변경 감지 시 이미지의 재획득 없이 해시 비교가 가능하다.
- 요청 예산은 monitor 단계에서 끝나지 않고, `HttpContentFetcher`가 실제 HTTP 시도(최초 + 각 리디렉션)에 대비해 차감한다. 예산 소진 시 `transport.request_budget` 오류로 중단한다.
- `create_monitor_job()`은 `execution_key`(수집 회차)로 멱등 키를 분화할 수 있고, 빈 문자열 키는 거부한다.

## 검증

- 테스트(전체): DB 없이 `pytest -q` → `497 passed, 37 skipped, 0 failed` (37 skip에는 옵트인 통합/DB 테스트 포함; `tests/test_extraction_worker.py`도 여기 포함) / PostgreSQL 포함 전체 → `532 passed, 2 skipped, 0 failed`. 1 warning은 로컬 개발 설정에서 발생.
- 정적 검사: `ruff check app tests` 통과, 변경 파일 포맷 정리 완료.
- DB: Alembic `009`는 부가 정의만 포함하며, 이전의 001–008은 수정하지 않았다. 실제 라이브 DB는 현재까지 `009` 상태이며 이 변경은 기존 집계/공개 데이터를 건드리지 않는다.
- 평가 실행: 위 PART D는 저장 없이 호출만 수행한 일회성 측정이다.

## 미해결 사항 · 리스크

1. 실제 OCR 실행/인식률 비교는 아직 미실시. 바이너리 미설치 상태에서 문서를 "측정'으로 서술하지 않았기 때문에, OCR 성능은 이 문서의 어떤 수치에도 나타나지 않는다.
2. 후보 중복(2~3배)은 모델·어댑터의 기본 동작이므로, 후보자 정규화 레이어에서 dedupe 정책을 정해야 한다(현재는 생성만, 병합 없음).
3. 7건의 실패가 재시도만으로 해소되는지 확인 필요. 재현 시 `OllamaStructuredExtractionModel`의 timeout과 배치 동시성을 분리해 측정해야 한다.
4. 로컬 모델의 결과는 여전히 "후보"이며, 계약상 판매자가 검증한 상태가 아니므로 어떤 경우에도 자동으로 공개하지 않았다.

## 데이터/경계 준수

- 사용된 이미지·텍스트는 전부 합성이며, 실제 매장 정보·외부 원문·SEMAS 응답은 사용하지 않았다.
- `ses1`, `Docs/draft.md`, 사용자 제공 `SEMAS_OpenAPI_guide_260805.txt`에는 손대지 않았다(후자는 작업 참조용으로 읽기만 함).
- 실험 중 임시 파일(`run_eval.py` 등)은 저장소 외부(`C:\Users\wns53\AppData\Local\Temp\`)에 두었다.

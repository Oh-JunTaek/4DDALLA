# EXAONE-2.5 — 선택형 구조화 추출 어댑터 POC

- 구현 위치: `app/promotion/exaone_extractor.py`
- 계약: 기존 `StructuredExtractionModel`(`app/promotion/extraction.py`)을 그대로 사용하며, `ExtractionModelRequest`를 받아 `ExtractionModelResponse`를 반환한다.
- 상태: 로컬 구현·계약 테스트 완료. 실제 모델 호출은 아래 옵트인 평가 경로에서만 수행한다. 원격 API 킬 스위치나 서버 자동 호출은 이 저장소에 포함하지 않았다.

## 1. API 계약

공식 문서의 K-EXAONE 2.5 엔드포인트를 사용한다.

- URL: `https://api.exaone.ai/v1/chat/completions`
- 인증: `Authorization: Bearer <EXAONE_API_KEY>`
- 모델 식별자: `k-exaone_v2.5` (문서 기준)
- 요청: `messages`, `max_tokens`, `temperature`, `reasoning_effort`, `stream=false`
- 응답: OpenAI 호환 `choices[0].message.content`, `usage.prompt_tokens`/`completion_tokens`/`reasoning_tokens`

모델 문서에는 별도 JSON 모드/스키마 기반 응답 형식이 설명되어 있지 않으므로, 이 어댑터는 응답 스키마만 가정하지 않는다. 추출 계약은 시스템 프롬프트와 사용자 프롬프트에 명시하고, 실제 응답은 `ExtractionModelResponse.model_validate`로 엄격 검증한다. 따라서 파싱 실패와 스키마 위반을 별도 `extraction.model.json_parse_failed`, `extraction.model.schema_invalid` 오류로 구분한다.

허용되는 환경 변수는 `EXAONE_API_KEY` 하나이며, 이 문서의 어떤 파일에도 키 값을 기록하지 않는다. 호출자는 반드시 API 키를 명시적으로 주입해야 하며, 키가 없으면 생성 단계에서 실패한다.

## 2. 안전 경계

- 외부 AI 전송 전 게이트는 `PromotionExtractor`의 기존 `ProcessingExecutionMode`와 `GrantProcessingPreflight`를 사용한다. 외부 실행 모드는 `EXTERNAL_AI_TRANSFER` 목적이 별도로 허용되어야 한다.
- 페이지 안의 문구는 시스템 프롬프트에서 데이터로 취급하도록 경계 표시(`<document>`)를 유지하며, 지시문으로 해석하지 않는다.
- 응답은 후보 단계까지만 반환한다. `PromotionValidator`와 별개로 자동 공개·자동 게시하지 않고, 상위 `PublicationService`의 기존 승인 경로를 우회하지 않는다.
- 요청 실패는 재시도하지 않는다. 응답 본문을 로그에 남기거나 `ProviderExecutionError`의 메시지에 포함하지 않는다. 진단값은 경과 시간, 상태 코드, 토큰 수, 종료 사유 등으로 제한된다.
- API 키는 URL, 예외 메시지, 진단 정보, 테스트 코드에 넣지 않는다. 로컬 프로세스 환경에서만 주입한다.

## 3. 선택형 교체 지점

`build_structured_extraction_model(provider_id, ...)`는 다음 프로바이더를 제공한다.

- `ollama` 또는 `local` → 기존 `OllamaStructuredExtractionModel`
- `exaone` 또는 `k-exaone` → `ExaoneStructuredExtractionModel`

이 함수는 모델을 명시적으로 선택하며, 알 수 없는 provider ID에는 예외를 발생시킨다. 실제 모델 호출은 각 어댑터의 `extract()`에서만 일어나고, 테스트는 가짜 `post` 콜백으로 대체한다.

## 4. 합성 평가 (2026-12-03, 제한적 결과)

`scripts/evaluate_exaone.py`는 `tests/fixtures/long_run_09_eval.json`의 합성 20개 사례를 불러오고, 요청 간 1초 지연과 단일 동시성을 적용했다. 이 실행은 성공 12건, 실패 8건이었다. 실패에는 재시도 없음 원칙을 적용했으므로 실패를 다시 실행하지 않았다.

성공 12건의 서비스 측 지표는 다음과 같다.

| 항목 | 값 |
| --- | ---: |
| 평균 요청 완료 시간 | 31.36초 |
| 최소/최대 완료 시간 | 6.78초 / 56.83초 |
| 프롬프트 토큰 합계 | 6,679 |
| 완료 토큰 합계 | 16,234 |
| 평균 완료 토큰/성공 요청 | 1,353 |

completion 토큰에서 reasoning 토큰 비율은 제공된 응답에서 0으로 기록되었다. 이는 모델이 내부 추론을 노출하지 않았거나 `usage`가 제공되지 않은 경우를 모두 포함할 수 있으므로, "추론을 사용하지 않았다"는 결론으로 사용하지 않는다.

### 4.1 이번 실행에서 측정하지 않은 것

`evaluate_exaone.py`의 첫 번째 실행에서는 응답별 항목 정확도·행사 후보 일치율·중복률·근거 인용 검사 등을 계산하는 집계 결과를 파일에 기록하기 전에 직렬화 오류가 발생해 해당 결과가 보존되지 않았다. 모델 응답을 다시 실행하지 않았고(재실행은 승인된 예산과 "실패 시 무의식적 반복 금지" 원칙에 어긋남), 남은 로그만으로는 항목별 정확도를 복원할 수 없었다.

따라서 이 실행은 **호출 성공률과 지연·토큰 사용량의 스냅샷**으로만 취급하며, 아래 항목에 대한 성능 주장으로 사용하지 않는다.

- 유효 행사 후보 생성률
- 가격/조건 정확도
- 중복 후보율
- 근거 없는 수치·인용
- 분류 정확도 및 오분류율

집계 로직 자체는 `_evaluate_response`에 남아 있으며, 다음 실행에서는 정상 직렬화된다. 이 문서의 수치는 해당 항목들의 통과를 의미하지 않는다.

## 5. 검증

- `tests/test_exaone_extractor.py`: 11개 테스트. 응답 파싱, Markdown fence 제거, JSON/스키마 실패의 구분, 시간 초과/연결 실패, 401/403/리다이렉트/예산 소진, 키 비노출, HTTPS/자격증명/호출 예산 검증을 포함한다.
- 실제 HTTP 호출은 테스트에 포함하지 않는다. 테스트는 `post` 인자와 합성 이벤트만을 사용한다.
- 전체 DB-free 스위트와 함께 통과 여부를 확인해야 하며, 실제 API를 사용하는 테스트는 만들지 않는다.

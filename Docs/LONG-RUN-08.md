# 4 DDALLA — LONG-RUN-08 진행 관리 (2026-12-02)

- 기준 브랜치: `develop`
- 기준 HEAD: `9cf96ef` (LONG-RUN-07 종료 지점)
- 성격: 이번 업무의 구현·검증 기록. 공급자 선정, 실제 운영 수치, 실제 OCR/LLM 모델 선택은 사용자의 결정 사항으로 남긴다.
- 원칙: 실제 공식 사이트·공급자·유료 API·SEMAS를 호출하지 않는다. HTTP 검증은 합성/통제된 테스트 대상에만 수행하고, 앱에서도 실제 네트워크 모드를 기본 비활성화한다. 실제 매장 정보나 실제 원문은 테스트·문서·AI 전송에 사용하지 않는다.

## PART 상태

| PART | 목표 | 상태 |
|---|---|---|
| A | 운영 전 공개 판정·큐·권한·동일성 안전성 결함 수정 | 구현·검증 완료(008 추가형, 격리/개발 DB 확인) |
| B | 공식 출처 등록·검수 및 SourceMonitor 작업 생성 | 구현·로컬 검증 완료(무승인 자동 생성 차단) |
| C | 안전한 HTTP transport와 콘텐츠 변경 감지 확장 | 구현·loopback 검증 완료(allow-list·DNS pinning·redirect/size caps) |
| D | 실제 수집 워커와 지속화·체크포인트 연결 | 부분 구현(claim→persist/checkpoint; 스케줄러·실네트워크 미사용) |
| E | 소규모 공식 채널 POC 계획서 및 OCR/LLM·검색 공급자 의사결정 자료 | 미착수 |
| F | 합성 PostgreSQL 통합 경로·전체 검증·보고 | 부분(로컬 통합 테스트 추가; POC/최종 보고 미완) |

상세 기록은 PART가 완료될 때마다 이 문서에 추가한다. 구현 전 확인 사항: AGENTS.md상 사용자 승인 없는 외부 네트워크·실제 수집·유료 API·main/PR/배포는 금지이며, `Docs/DECISIONS.md`의 OPEN 항목은 임의 확정하지 않는다.

## PART A — 운영 전 필수 결함 수정

### A.1 공개 API의 권위 있는 현재 상태 검사

- 추가형 revision 008에서 `promotions.cancelled_at`과 `store_display_state`(운영 상태·긴급 차단·표시 권한·표시 만료·재검증 필요)를 추가한다.
- `find_published_projection()`은 현재 projection JSON만 신뢰하지 않고 현재 시점의 권위 상태를 함께 검사한다.
  - 최신 promotion revision과 해당 revision의 `VALIDATED` 상태
  - 최신 `store_promotions` 지점 판정(현재 CONFIRMED가 아니면 확정 공개 차단)
  - `promotions.cancelled_at`과 projection의 종료 시각
  - `store_display_state`의 OPEN/CLOSED/UNKNOWN, emergency 차단, 표시 권한·만료, 재검증 필요 여부
- 상태를 확인할 수 없으면 기본 차단한다. 단, 기존 projection의 종료 시각 및 공개 필드 위생 검사는 계속 유지한다.
- projection의 중첩 `items`와 유형별 가격·수량 필드도 공개 스키마에 맞는지 재검증하고, 형식이 잘못된 기록은 노출하지 않는다.
- 공개 API 경로에는 어떤 수집·OCR/LLM·재검증 호출도 추가하지 않는다.

### A.2 결정의 원자성과 이력 보존

- 같은 `(매장, 행사)`의 `retired_at IS NULL` 공개 기록은 하나만 존재하도록 partial unique index를 추가한다.
- `record_publication()`은 현재 기록을 선택적으로 조회한 뒤 INSERT하는 방식만 쓰지 않는다. 매장·행사 쌍에 대한 거래 수준 직렬화와 기존 행 무효화를 같은 트랜잭션 안에서 수행한다.
- 새 revision 또는 다른 결정이 저장되면 같은 매장·행사의 이전 공개 기록을 모두 `retired_at`으로 무효화한다. 행은 삭제하지 않는다.
- 기존 `store_promotions` 행이 있으면 상태·이유·근거를 갱신하되, 수동 판정(`decision_source='MANUAL'`)은 자동 결과로 조용히 덮어쓰지 않는다.
- 동일한 idempotency key의 반복은 새 행을 만들지 않고 기존 결정으로 취급한다. HIDDEN 이후 재승인은 새로운 세대 기록으로 가능하다.

### A.3 콘텐츠 접근 권한 이력

- `_access_grant()`는 단순히 `revoked_at IS NULL`인 모든 과거 행을 합쳐 권한을 복원하지 않는다.
- 목적별 최신 승인이 이미 철회되었다면 해당 목적은 권한을 주지 않는다. 미래 `granted_at`은 자격을 주지 않으며, 이미 유효한 과거 승인을 소급 해제하지 않는다.
- 철회된 이벤트가 최신인 경우 이전 승인으로 권한이 부활하지 않도록 막는다.
- identity/collection 상태는 최신 유효 이벤트에서 읽고, 어떤 확인도 불가능하면 기존의 보수적 기본값을 유지한다.
- `EXTERNAL_AI_TRANSFER`는 `PROCESSING`과 별개 목적이며, 접근 권한만으로 외부 AI 전송을 승인하지 않는다.

### A.4 작업 큐 안전성

- `next_attempt_at` 이전에는 claim하지 않는다.
- 최대 시도 횟수를 초과한 작업은 재획득하지 않는다.
- 만료된 lease를 가진 이전 작업자의 `succeed/fail/block`은 결과에 반영하지 않는다.
- 작업 소유자·시행권 검증은 worker ID 문자열 일치에만 의존하지 않는다. lease token/attempt 세대를 포함해 검증한다.
- 실패·중단 시 attempt와 오류 기록은 보존하고, 반복적 enqueue는 멱등 키의 DB 제약으로 보호한다.

### A.5 행사·매장 동일성

- 동일 콘텐츠·동일 후보의 반복 저장이 의도 없이 새 revision을 만들지 않도록 후보 UUID와 event identity를 분리한다.
- 모델 교체 결과를 동일 event로 연결할 근거가 부족하면 새 revision은 검수 대기 상태로 유지한다.
- 브랜드 ID가 없는 독립 매장도 공식 출처와 내부 store_id를 잇는 직접 근거가 있으면 자체 행사 적용을 판정할 수 있게 한다. 전국 공통 프랜차이즈 scope와 단일 지점 scope는 서로 구분한다.

### PART B — 공식 출처 등록과 검수 경계

- `app/discovery/source_registry.py`의 `register_official_source()`는 정확히 하나의 내부 브랜드 또는 매장에 연결된 후보 source를 만들고, `REVIEW_REQUIRED`/`UNKNOWN`에서 시작한다. 등록만으로 공식성이나 수집 권한이 승인되지 않는다.
- `review_official_source()`는 명시적인 신청 변경만 반영하고, 각 검수 근거를 `source_evidence`에 append한다. 이전 판정을 덮어쓰지 않으며, 변경 여부를 결과로 반환한다.
- `create_monitor_job()`은 source의 정체성이 `VERIFIED`이고 수집 권한이 `ALLOWED`일 때만 `source_monitor` 작업을 멱등 생성한다. 미승인 source는 계속 거부되어, 승인된 것처럼 보이는 작업이 생기지 않는다.
- 검수는 자동 판정이 아니라 운영자의 명시적 결정이며, 이 모듈은 외부 URL을 공식 사이트라고 검증하거나 실제 방문을 수행하지 않는다.

### PART C — HTTP transport와 응답 판정

- `app/discovery/http_transport.py`는 `SourceMonitor`가 주입받는 실제 fetch 구현이다. 최초 요청과 각 redirect마다 scheme/host/port allow-list와 URL 내 자격정보 부재를 재검사하고, URL 검사에 사용한 DNS 결과를 실제 socket 접속에 고정해 별도 재해석을 막는다.
- literal/internal/loopback/private/link-local/reserved/multicast 주소는 기본 거부하며, 테스트 전용의 private-host 스위치는 애플리케이션 기본값이 아니다. redirect는 3회 상한과 단계별 재검증을 적용하고, 선언 크기·실제 바이트·압축 해제 크기에 각각 상한을 둔다. 실패는 구조화된 `TransportError`로 전달되며 URL이나 응답 본문은 오류 메시지에 남기지 않는다.
- 네트워크 접촉 없이 loopback 테스트 서버만 사용하는 8개의 transport 테스트를 통과했다. 실제 외부 사이트·DNS·공급자는 호출하지 않았다.
- `SourceMonitor.observe_response()`가 이미 가져온 `FetchedContent`를 두 번 fetch하지 않고 동일한 `_observe` 경로로 판정한다. 지원하는 text 계열 content type도 XML/Feed/JSON 계열로 넓혔다.

### PART D — 수집 워커와 지속화

- `app/discovery/collection_worker.py`는 `JobQueue`에서 이미 `RUNNING` 상태와 lease를 획득한 작업만 처리한다. source/link를 현재 시점에서 다시 읽고, 승인되지 않은 status는 fetch 없이 `PERMISSION_BLOCKED`로 전환한다.
- payload의 URL이 등록된 canonical URL과 다르거나 URL 안전성 검사를 통과하지 못하면 fetch하지 않고 실패 처리하며, HTTP로 수집할 수 없는 method도 거부한다. 실제 fetch는 호출자가 주입한 fetcher로 한 번만 수행한다.
- 변경된 응답만 `ContentVersion`/block으로 저장하고 `ContentAccessEvent`와 `SourceCheckpoint`를 함께 남겨 이후 추출 작업의 멱등 재진입 근거로 사용한다. 저장 후 `promotion.extract` 작업을 기존 `(job_type, idempotency_key)` 제약으로 한 번만 생성한다.
- 구현 과정에서 `ContentVersion.source_content_id`가 `sources.id`가 아니라 `source_contents.id`를 가리킨다는 점을 확인하고, source별 버전 번호가 연속되도록 `source_contents` join으로 버전 번호를 계산하도록 수정했다.
- 합성 fetcher를 사용한 live-DB 테스트 2개(새 버전 저장, 권한 미승인 시 fetch 없이 차단)를 통과했다. 이 워커는 스케줄러나 상시 프로세스가 아니며, 실네트워크·OCR/LLM·공급자 선택은 아직 활성화하지 않는다.

# 4 DDALLA — LONG-RUN-03 진행 관리 (2026-12-02)

- Related directive: LONG-RUN-03 — 서현역 실데이터 수집·StoreDiscovery 마무리 및 운영 인계
- 기준: `develop` `ade8ef9` (이 문서 작성 직전 기준선)
- 원칙: 실제 코드·테스트·실DB 검증을 통과한 부분만 완료로 표시한다. 실제 외부 호출은 승인된 예산 범위 내에서 수행하고, 응답 원문·매장명·개인정보로 보이는 값은 문서와 Git에 기록하지 않는다. 합성 공급자를 이용한 테스트는 실제 수집 성공과 구분한다.

## PART 상태 요약

| PART | 목표 | 상태 |
|---|---|---|
| A | 데이터 이용 권한·정책 등록 및 계약 문서화 | **진행/부분 완료** — `semas` 공급자·15012005 정책 버전은 dev DB에 존재하고, 공급자별 `data_use`는 정책 조회로 계산하도록 변경 완료. 재현 가능한 idempotent 등록 스크립트 추가. |
| B | 실행기 CLI의 공급자·예산·저장·페이지핑 배선 | **구현 및 회귀 검증 완료(실호출 포함)** — 합성 공급자뿐 아니라 실제 SEMAS 1페이지 호출까지 일반 경로로 검증. 영구 원장·정책 기반 권리·페이지 무결성 보완. |
| C | 서현역 실데이터 POC | **실제 수집·저장 완료** — 3,139개(800 m), 3,755개(1,000 m) 신규/갱신 저장, 동일 배치 재처리 멱등성 확인. |
| D | SourceDiscovery 연결 | **부분 완료** — 저장된 매장 투영에서 SourceDiscovery 입력을 만드는 결정적 브릿지와 합성 통합 시험 추가. 공급자 후보/외부 API는 미연동. |
| E | 프론트엔드 인계 | **완료** — `Docs/FRONTEND_HANDOFF.md` 작성. 프론트엔드 코드·디자인 변경 없음. |

## PART A — 권한·정책

- 실DB에 `semas` 공급자(ACTIVE), 데이터셋 `15012005`, `policy_version=1`이 존재하며 목적별 허용/불허 행이 명시되어 있다.
- `app/discovery/runner.py`는 더 이상 SEMAS 공급자에게 고정 `STORE_ALLOWED`를 부여하지 않는다. 호출 단계에서
  `app/storage/policy.py::resolve_provider_rights`로 현재 시점의 등록 정책을 확인한 뒤, 허용이 확인된 경우에만
  `data_use`를 주입한다. 정책이 없거나 모호하거나 거부되면 공급자는 `UNKNOWN`을 유지하고 엔진이 검색 전에 차단한다.
- 실제 저장 시의 최종 승인은 기존 `StoreStorage`가 다시 수행한다. 즉, 실행 단계의 선언과 저장 단계의 서버 판정은 별개다.
- `scripts/register_semas_policy.py`는 idempotent하며 기본이 dry-run이다. 기존 공급자·정책을 삭제하거나 덮어쓰지 않고,
  존재 여부만 출력한다. 새 행을 만들 때도 공식 출처 URL과 체크 시각을 요구한다.
- dev DB 정책 사실 확인(읽기 전용): `semas`, `15012005`, version 1, `STORAGE` 및 `SERVICE_DISPLAY` 허용.

## PART B — 실행기·예산·페이지 유효성

- `_store_stage`의 대상 단계가 조건 없이 `skipped`로 돌아가던 결함을 제거했다. 저장은 `--store` 경로와 연결된 sink에서
  수행되며, 성공/갱신/불변/스킵 카운터가 단계별 출력에 남는다.
- `_build_provider_registry`는 `semas`, `synthetic`만 명시적으로 구성한다. `semas`의 기본 권리는 `UNKNOWN`이며,
  등록 정책에서 `STORAGE` 허용을 확인한 경우에만 `STORE_ALLOWED`로 승격된다.
- 저장 단계의 `partial`/`blocked`/`error`를 구분한다:
  - `persisted=0, skipped>0` → `blocked`
  - 일부 저장 + 일부 스킵 또는 스킵 존재 → `partial`
  - 저장 예외 → `error`
  - 모든 후보가 정상 저장/갱신/불변 → `ok`
- `_store_stage`에서 `skipped`만 별도로 보고하지 않고, `persisted`와 `skipped`를 함께 노출한다. 기존 저장 테스트는
  실제 저장 경로의 카운터를 검증한다.
- HTTP 예산:
  - 실제 SEMAS 호출은 `--budget-ledger`가 없으면 거부된다.
  - `HttpBudget`은 기존 JSON 원장의 `used`를 복원하고, cross-process sidecar lock 아래 원장을 재확인한 뒤
    증분한다. 실행 도중 원장이 사라지거나 disk 값이 메모리 값보다 작아지면 초기화가 아니라 실패로 처리한다.
  - 한 실행에서 사용할 수 있는 total, rate, concurrency를 동시에 적용하며 1 req/s · 동시 1 · timeout 30s · no auto-retry는 유지한다.
  - 손상되었거나 오래된 `used` 값은 원자적으로 덮어쓰지 않고 오류를 반환한다.
- 페이지 정합성:
  - `totalCount`가 있는 응답은 페이지별 기대 row 수와 정확히 일치해야 한다. 페이지 시작/끝을 벗어난 페이지, 중간의
    짧은 페이지, totalCount 불일치는 `response.page_count_mismatch` 또는 `response_schema_invalid`로 실패한다.
  - totalCount가 없는 응답의 완전한 페이지는 후속 페이지 가능성을 유지하고, 짧은 페이지는 완료로 처리한다.
- 모든 단계 기능은 단위/통합 테스트를 통과했다.

## PART C — 서현역 실제 수집

- 사용한 좌표는 위도 37.3851167 / 경도 127.1232944이다. 좌표는 역의 공개 위치 자료에서 확인한 고정값으로 배치 실행 인자로
  받았으며, 반경 검색은 실제 제품 반경 800/1,000m를 그대로 사용했다. 좌표 자체를 변형하거나 매장 위치로 추정하지 않았다.
- 공식 업종 목록은 대분류 `I2`(음식점), 중분류 `I212`(음료/커피), 소분류 `I21201`(카페), `I20501`(베이커리 전문점)으로
  확인했다. 이는 공급자 원문 코드이며, 서비스 업종 분류를 임의로 확정하지 않고 그룹화/집계 목적으로만 대응시켰다.
- 첫 실행은 `batch_id=longrun03-20261202-r800-01`, 반경 800 m로 수행했다.
  - 수집: 성공, 후보 3,139
  - 저장: `created=3139`, `updated=0`, `unchanged=0`, `skipped=0`
  - 실행 종료 코드 0
- 동일 `batch_id`의 두 번째 실행에서도 같은 수집 경로를 다시 수행했다. API 호출은 반복됐지만 저장 결과는
  `created=0`, `updated=0`, `unchanged=3139`, `skipped=0`으로 확인됐다. 즉 동일 배치는 중복 관측을 추가하지 않았다.
- 이어서 `batch_id=longrun03-20261202-r1000-02`, 반경 1,000 m로 새 배치를 실행했다.
  - 수집: 성공, 후보 3,755
  - 저장: `created=616`, `updated=3139`, `unchanged=0`, `skipped=0`
  - 새 배치의 616개 매장만 신규 생성됐고 기존 3,139개 참조는 동일한 내부 UUID를 유지한 채 새 관측을 추가했다.
- 저장 후 실DB 집계:
  - `stores` = 3,755, `provider_place_refs` = 3,755, `place_observations` = 6,894
  - `showing` 조회 기준: 반경 800 m → 3,139개, 반경 1,000 m → 3,755개
- 상품 구분 집계는 원장의 `category_*` 값을 그대로 사용했다. 1000 m 결과 기준 `I21201`(카페) 행 297건, `I20501`(베이커리)
  행 13건이 확인됐다. 이는 관측 행 기준이며, 매장 수를 별도로 세는 통계와는 구분된다. 전체 세부 범주는 모델에
  노출하지 않고 집계 수치만 보고한다.
- 원장은 중복·누락 없이 유지됐다. 실제 수집 결과의 변경은 이 문서의 PART A/C에 기록된 현행 DB 상태를 사용했고,
  별도 데이터 삭제나 기존 관측의 강제 덮어쓰기는 하지 않았다.

### 실DB 권한·배치 검증

- 정책 조회: `semas`, 데이터셋 `15012005`, `policy_version=1`이 ACTIVE 상태이며 STORAGE 권한이 허용됨을 확인.
- 저장 후 `StoreStorage`의 `persisted`/`skipped` 카운터와 실제 `Store/Observation`이 일치했다.
- `tests/test_store_storage.py`의 기존 실DB 게이트 테스트가 이 데이터가 있는 상태에서도 통과하도록 절대 건수 대신
  실행 전후 차이를 검증하도록 보강했다. 이는 기존 데이터를 지우거나 덮어쓰지 않으면서 게이트의 의미를 유지한다.

## PART D — SourceDiscovery 연결

- `app/discovery/source_link.py`에 `build_source_discovery_input(StoreView)`를 추가했다. 이미 표시 권한이 확인된
  매장의 `display_name`과 `branch_name`만 검색 보조어로 사용하고, 주소는 문맥으로 보존한다.
- 동일 결정적 규칙으로 SourceDiscovery 입력을 구성할 수 있는지, 유효한 이름이 없을 때 `None`인지도 `test_source_discovery.py`에서
  검증한다.
- 기존 원본 통합 시험(`tests/test_source_discovery_integration.py`)은 `StoreDiscovery → StoreStorage →
  read/find_stores_within → SourceDiscovery`의 합성 경로를 계속 검증한다.
- 실제 외부 검색 공급자 호출은 없으며, SourceDiscovery는 `REVIEW_REQUIRED`와 `UNKNOWN` 수집 권한을 유지한다.
  D의 나머지인 외부 검색 공급자 후보/공식 이용조건은 확인된 문서 범위만 정리하며, 실제 가입·호출은 하지 않는다.

## PART E — 프론트엔드 인계

- `Docs/FRONTEND_HANDOFF.md`에 현재 `/api/v1/stores` 요청/응답 필드, 800/1,000 m 반경, limit/category, 오류 상태,
  표시 권한/비노출 경계, 합성 예시를 정리했다.
- 이 API는 할인/혜택 정보 API와 분리되어 있다. 현재 응답은 가격·할인·쿠폰/유효기간 정보를 포함하지 않는다.
  이 문서를 근거로 향후 할인 정보 화면을 구현해서는 안 된다.
- 프론트엔드 코드와 디자인은 이 작업에서 수정하지 않았다.

## 예산·검증 메모

- 원장 파일은 작업 시작 시 이미 `used=9`였고, `total_calls=100`을 임의로 낮추지 않았다. 원장의 초기값은 재기록
  하지 않았다. 이번 단계 종료 시 사용값은 29로, 실제 호출 성공/실패를 모두 포함한 누적값이다.
- 카테고리/coordinate 조회와 실제 본 검색을 포함해 약 20회의 예산이 추가 사용됐고, 그 결과 `used=29`다. 이는
  본 문서의 실제 실행 이전에 기록되어 있던 9회를 덮어쓰지 않은 값이다.
- 실제 수집된 장소 데이터는 재처리·삭제·재저장을 평가 도구로 수정하지 않았다. 위 카운트는 이 시점의 저장소 스냅샷이다.

## 이 단계의 커밋

- `d61093d` — 정책 기반 `data_use` 판정, 영구 원장·페이지 무결성, 저장 결과 구분, SourceDiscovery 브릿지와 관련 테스트/스크립트.
- `c6dce9b` — `Docs/LONG-RUN-03.md`, `Docs/FRONTEND_HANDOFF.md`, `Docs/HANDOFF.md` 갱신.


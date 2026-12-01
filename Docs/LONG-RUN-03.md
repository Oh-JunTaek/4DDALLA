# 4 DDALLA — LONG-RUN-03 진행 관리 (2026-12-02)

- Related directive: LONG-RUN-03 — 서현역 실데이터 수집·StoreDiscovery 마무리 및 운영 인계
- 기준 로컬 `develop` HEAD: `e11228b` (문서 작성 시점 기준선; 이후 변경은 하단 커밋 기록에 누적)
- 원칙: 코드·테스트·실제 검증을 통과한 부분만 완료로 표시한다. 실제 외부 호출·영구 저장·모델 입력은 별도 승인 경계이며, 승인 전 호출은 0회로 유지한다. API 키·실데이터 원문·응답 본문·연결 정보는 문서와 Git에 기록하지 않는다.

## PART 상태

| PART | 목표 | 상태 |
|---|---|---|
| A | 실제 매장 데이터 이용 권한·정책 등록 및 그 경계의 문서화 | PARTIAL — 개발 DB에는 공급자/정책 레지스트리 상태가 기록되어 있으나, 재현 가능한 seed·미러그레이션·의도 문서화가 본 작업에서 마무리되지 않음 |
| B | 수집 실행기 CLI의 공급자 레지스트리·예산·저장 단계 실제 배선 | PARTIAL — registry/저장-단계 배선과 회귀 검증 완료. 실제 SEMAS 호출 경로는 승인·키 경계로 미실행 |
| C | 서현역 실데이터 POC 수행 | BLOCKED-PENDING — 권한·좌표·예산 승인 및 실제 호출 필요 |
| D | SourceDiscovery와 수집 실행 경로 연결 | not-started — 기존 SourceDiscovery 구현과의 연계 미착수 |
| E | 프론트엔드/운영 인계 문서 | not-started — `Docs/FRONTEND_HANDOFF.md` 아직 없음 |

## PART A — 권한·정책 경계

- 개발 DB에는 `semas` 공급자 행(ACTIVE), 데이터셋 식별자 `15012005`, 데이터 이용 정책 버전과 목적별 판단 행이 조회 가능한 상태로 등록되어 있다. 이 작업은 DB 운영 행위였으며, 저장소에 seed 스크립트·Alembic 변경으로 포함하지 않았다.
- 따라서 현재 상태는 "운영 DB에 단독 소유한 설정"이며, 코드에서 재현 가능한 초기 데이터로 보증되지 않는다. 정책 유효성·목적 판정은 기존 `app/storage/policy.py`의 서버가 매 저장/조회 시 다시 검사한다.
- 공개 API 페이지의 "이용허락범위 제한 없음" 표시는 1차 근거이며, 목적별 허용(예: `STORAGE`·`SERVICE_DISPLAY`, `EXTERNAL_AI_TRANSFER` 등 미허용)의 최종 확정은 사용자/법무 검토 경계다. 이 상태는 변경하지 않는다.

## PART B — 수집 실행기 배선

- [x] `runner.py`에 `_build_provider_registry`를 추가했다. `synthetic`은 결정적 합성 공급자, `semas`는 실제 SEMAS 공급자로 등록하며, 요청되지 않은 공급자를 조용히 대체하거나 합성 데이터로 대체하지 않는다. 알 수 없는 id는 `1.providers` 단계에서 `registry.provider_missing`으로 차단된다.
- [x] 실제 `semas` 공급자는 `DataUseRights.STORE_ALLOWED`를 선언하고, `budget`을 함께 전달한다(예산 없는 실호출은 어댑터 단계에서 거부).
- [x] `_store_stage`의 도달 불가능한 조기 `skipped` 반환을 제거하여, `store=True`일 때 실제 `StoreSink.store()` 경로와 결과 집계가 실행되도록 했다.
- [x] `--store`일 때만 DB 엔진·세션·`StoreStorage`를 생성하고, 실행 종료 후 `store_session.close()`를 호출한다. 저장은 실호출이 함께 지정된 경우에만 허용되며, 드라이런에서는 데이터베이스에 접속하지 않는다.
- [x] 단계 판정은 발견 결과의 `ExecutionStatus`를 그대로 검색 단계에 매핑하며(`SUCCESS`→`ok`, `PARTIAL`→`partial`, `RESTRICTED`→`blocked`, `FAILED`→`error`), 검색 성공 여부를 저장 단계의 성공으로 간주하지 않는다. 저장 단계는 `created`·`updated`·`unchanged`·`skipped` 카운터와 차단 코드를 별도로 보고한다.
- [x] 회귀 테스트 `tests/test_runner.py::test_provider_registry_registers_explicit_ids`를 추가했다. 기존 저장 단계 테스트도 이제 실제로 sink를 호출하는지 검증한다.
- [x] CLI 드라이런과 합성 공급자 기반의 실모드 경로(`--real-call --provider synthetic --budget 1`)를 로컬에서 확인했다. 외부 네트워크 호출 없이 단계 보고와 종료 코드까지 완주했으며, 후보 집계는 입력 좌표·설정에 따라 달라졌다.
- [ ] 실제 SEMAS API 호출·응답 파싱 경로는 이번 작업에서 수행하지 않았다. 실제 호출은 승인된 예산과 명확한 호출 근거가 확보된 뒤 별도로 수행해야 한다.

## PART C — 서현역 실데이터 POC

- 미착수. 실제 호출 전에는 다음 경계가 확정되어야 한다: (1) 공식 좌표·반경의 출처, (2) 해당 데이터셋/API 키의 사용 승인과 호출 예산, (3) 저장할 장소 레코드의 데이터 이용 판정.
- 현재 코드 경로는 닫혀 있지 않으며, 이 문서 작성 시점까지 실제 매장 정보의 영구 저장은 0건이다. `store` 단계는 실데이터를 저장할 수 있지만, 호출 없이 테스트/합성 공급자만으로는 실제 POC를 대체하지 않는다.

## PART D — SourceDiscovery 연결

- 기존 `app/discovery/source_discovery.py` 및 `source_contracts.py`는 계약·URL 안전성 스크리닝·후보 검증 규칙의 기반으로 남아 있으나, 본 수집 러너와의 연결은 별도 경로가 필요하다.
- 수집된 `ProviderPlaceRef`(공급자/외부 ID)를 SourceDiscovery 입력·저장 결과에 연결하는 작업은 이번 트래커에서 아직 수행하지 않았다.

## PART E — 인계 문서

- `Docs/FRONTEND_HANDOFF.md`는 작성하지 않았다. P0 프론트엔드에는 이번 백엔드 배선 변경이 노출되지 않았으나, 향후 `/api/v1/stores` 연동 전에는 별도 범위 확인이 필요하다.

## 커밋 기록

- `7d20b17` — runner 공급자 레지스트리·저장 단계 배선과 `tests/test_runner.py` 회귀 테스트.
- `e112a4a` — `HttpBudget`의 파일 기반 누적 회계 구현과 `tests/test_http_budget_persistence.py`.
- 이 문서와 `Docs/HANDOFF.md` 갱신은 별도 문서 커밋으로 기록한다.
# 4 DDALLA — P2-STORE-05 물리 저장 모델 구현 기록 (data_providers · policies · refs · observations)

- Related ticket: P2-STORE-05 (공공데이터 어댑터 및 매장 저장 기반 구현, 사용자 승인 2026-11-29)
- Status: **구현 기록(로컬, 검증 완료 확증)**. 신규 ORM(``app/db/models.py``) + Alembic revision **003**(``alembic/versions/003_p2store05_provider_storage.py``) 작성·커밋. rev 001/002 미수정, 기존 데이터 삭제 없음, 비밀정보 저장 없음.
- 검증 상태(2026-11-30, Docker 운영 권한 승인 후):
  - 오프라인 마이그레이션 SQL 방출 확인(연결 없음, 더미 URL, 값 비출력) + **옵트인 격리 검증 실DB 왕복 통과 79 passed**(001→003→001→003, 도메인+거버넌스 테이블·제약·지오메트리·인덱스·ORM 부분집합·스크래치 정리 — `tests/test_db_layer.py`).
  - **개발 DB 003 적용 완료(수정 범위 승인 티켓+사전 게이트·백업 조건 충족 시):** rev 002→003 추가형 upgrade 정상, 거버넌스 5테이블 존재·기존 테이블 유지 확인(다운그레이드·삭제 없음). 사전 백업: 기존 `4ddalla-20261125.dump`(pg_restore --list rc=0/35) + 003 직전 현행 백업(rc=0/62, 17,485B, `C:\Users\wns53\AppData\Local\4DDALLA\backups\`) — 로컬 전용, 값 비기록.
  - 재검증: 전체 스위트(라이브 포함) **281 passed, 2 skipped**(옵트인 격리 2 미실행 상태; 스킵 사유 문서화).
- 물리 타입·정규화·동시성 세부는 미검증·미승인 후보이며, 계약·정책 변경 시 보고 후 반영(DECISIONS.md 변경 관리).

## 1. 구현된 테이블(003 증분, additive)

| 테이블 | 핵심 컬럼(요약) | 제약·인덱스(요약) | 비고 |
|---|---|---|---|
| `data_providers` | `id` UUID PK, `provider_code`(안정 코드), `name`, `status`(ACTIVE/INACTIVE/RETIRED), `endpoint_base`(선택), `contract_version`(선택), `docs_checked_at`(선택), 생성/수정 | provider_code·status 인덱스, status CHECK | 외부 장소 ID 아님(외부 ID는 refs) |
| `data_usage_policies` | `id`, `provider_id` FK, `dataset_identifier`(NULL=공급자 단위), `policy_version`, `basis_url`(필수), `checked_at`(필수), `effective_from`/`effective_to`, `retention` | (provider,dataset,version) UNIQUE, version≥1 CHECK, 기간 CHECK | 버전 이력 보존(삭제 정책 아님) |
| `data_usage_policy_purposes` | `policy_id` FK PK, `purpose`, `allowed`, `note` | (policy,purpose) UNIQUE | 목적별 분리(기본 미허용=행 없음) |
| `provider_place_refs` | `id`, `provider_id` FK, `external_id`(외부 키), `store_id` FK, `first_seen_at`/`last_seen_at`, 생성/수정 | UNIQUE(provider,external_id) [DATA_MODEL §4], seen 범위 CHECK, 인덱스 3 | 외부 ID≠내부 UUID(ADR-006) |
| `place_observations` | `id`, `ref_id` FK, `batch_id`, `source`, `policy_id` FK, `collected_at`(수집), `provider_stated_at`(공급자 기준일, 선택), `display_name`(선택), `address`(선택), `category`(선택), `latitude`/`longitude`(선택), `source_reference`(선택), 생성/수정 | UNIQUE(batch_id,ref_id)(동일 배치 재처리 멱등), 좌표 범위 CHECK(부분 NULL 허용) | 기본 nullable — 값 미공급을 누락으로 위장하지 않음 |

## 2. 매장명·주소·검색정보 경계 결정(티켓 §6)

- **공급자 관측은 ``place_observations``에만** 담고 ``stores``에 중복 저장하지 않았다. 계보(레이어)=공급자 배치·수집시각·공급자 기준일·적용 정책 버전에 종속된 관측값이고, 독립 검증·갱신 주기·권리 근거가 다르다; 같은 값이 두 곳에 있으면 불일치 시 정본 분쟁이 생긴다. 독립적으로 사용할 권리가 확보된 매장 사실은 후속 ``store_facts`` 경계(기존 설계)로 유지.
- **``store_aliases``와 역할 비충돌**: 별칭 테이블은 공식·검증된 별칭/유효범위용이고, 공급자 표시명은 검증 판정이 아니다 — 자동 기입·동명 병합 금지. 동명이인 분리(외부 ID 기준)도 이 원칙을 따른다.
- **검색 이력**: 표시명·좌표 등 관측값은 배치 단위로 조회 가능(현행 계약상 후보 필드 그대로). 다만 현행 ``ProviderPlace``/``StoreCandidate``가 주소를 나르지 않으므로 주소값은 아직 어떤 경로로도 채워지지 않는다 — **후보 계약 확장(주소 등 필드 추가)은 별도 승인 사안으로 보류·보고**(추정 기본값 금지).
- **공급자 ID 체계 변경**: "세대 구분" 계약 변경은 **공급자가 ID 체계 변경을 공표·확인한 경우에만** 필요 — 본 티켓에서 그러한 확인 없음. 변경 확인 시 보고·승인 후 설계, 그전엔 외부 ID를 현행 계약대로 참조 계층에만 저장.

## 3. 권리 처리(티켓 §5)

- 목적별 분리(수집/저장/가공/내부 분석/서비스 표시/외부 AI 전송/재배포/상업적 이용)는 공유 Enum `PolicyPurpose` + 목적별 행으로 구현, **행이 없으면 미허용**.
- 정책 버전은 `basis_url`·`checked_at` 필수 — 근거 없는 허용 판정 불가. 미확인·만료(`effective_to` 경과)·비활성 공급자는 저장 차단 경로.
- 공단 데이터 이용 권한 다수 **미확인** → 기본 차단 상태로 구현(권한 부족을 ``STORE_ALLOWED``류로 승격하지 않음). 실제 공단 데이터 영구 저장 권한 확인·정책과 대조는 **후속(미확인)**; 합성 데이터 테스트는 권한과 무관하게 진행 가능·진행.
- 외부 AI 전송은 별도 목적 행이 허용되고 별도 승인되기 전까지 어떤 경로도 없음(기본 미허용).

## 4. 마이그레이션 검증 상태

- 003은 `down_revision="002"` 단일 증분; 다운그레이드는 스키마 역순 제거(행 복원 아님 — 002 문서화된 정책 준용).
- 기존 격리 검증(옵트인)이 001→head→001→head 왕복에서 head=003(도메인 6 + 거버넌스 5 테이블)과 001 상태(프로브만)를 단언하도록 갱신됨; 실제 실행은 Docker/사후조건 의존(미실행 시 보고).
- 개발 DB 적용·라이브 통합은 이 티켓 범위 밖(별도 승인). 개발용 `docker/.env`·볼륨 값은 어떤 문서·보고서·Git에도 기록하지 않음.

# 4 DDALLA — LONG-RUN-01 진행 관리 (2026-12-01)

- Related directive: LONG-RUN-01 (StoreDiscovery 완성 → 공단 실API 연동 → 서현역 POC → 수집 실행기/조회 API → SourceDiscovery 최초 구현)
- 기준 GitHub develop HEAD: `a614ce2`(작성 시점 기준선; 이후 PART A 커밋 추가 — 하단 커밋 기록 참조)
- 원칙: PART별 실제 코드·테스트·검증 후 개별 로컬 커밋 + `origin develop` 일반 푸시. 미실행/차단 항목은 완료로 표시하지 않는다. 키·실데이터 원본은 문서·Git·로그에 비기록.

## PART 상태

| PART | 목표 | 상태 |
|---|---|---|
| A | P2-STORE-06B 미완료 구현·검증 (계약 확장·이중 저장 게이트·정책선택 수정·트랜잭션 격리·공간 조회·004) | COMPLETE (커밋 `e203e54`·develop 푸시·원격 일치) |
| B | P2-STORE-07 공단 실API 연동 (권한 확인·예산 관리기·smoke·어댑터 수정·공식 업종 목록) | not-started |
| C | P2-STORE-08 서현역 실데이터 POC | not-started |
| D | P2-STORE-09 수집 실행기·조회 API·변경 수집 검토 | not-started |
| E | P3-SOURCE-01 SourceDiscovery 최초 구현 | not-started |

## PART A — 세부 완료 조건 / 진행

- [x] 시작 전 확인: AGENTS·HANDOFF·PRODUCT_SPEC·ARCHITECTURE·DATA_MODEL·ENGINE_SPEC·DECISIONS·BACKLOG·이전 P2-STORE 문서·공식 가이드; 실제 원격/로컬 상태 대조
- [x] `Docs/LONG-RUN-01.md` 생성(본 문서)
- [x] A.2 계약 확장: `ProviderPlace`/`StoreCandidate`에 dataset_identifier·지점명·도로명주소·지번주소·업종 대/중/소분류·서비스 업종·건물명·층/호·공급자 기준년월·실제 수집 시각(선택 누락 None/null, 기준년월 원시 보존·비변환, 서비스 업종 미채움-확정 매핑 없음). `StoreCandidate`→`PlaceObservation`(주소는 `address`, 지번 별도) 전체 경로 연결, 기존 공급자·합성 테스트 호환.
- [x] A.3 이중 게이트: 후보 `DataUseRights`(DISPLAY_ONLY/UNKNOWN/기타 → 차단) + 공급자 ACTIVE + 처리 시점 정본 정책의 목적별 `STORAGE` 허용. 미확인·표시전용·만료·미래효력·데이터셋 범위 불일치·목적 행 없음/거짓 → 신규 행 0(라이브 수용 테스트).
- [x] A.4 정책 선택 수정: 현재 시점(`processed_at`, 기본 현재 UTC; 수집 시각과 분리·우회 금지) 적용 버전·범위 확정, 복수 유사 적용 정책·모호성 기본 차단, 금지/미확인 시 과거 허용 버전 회귀 없음(순수 함수+라이브 테스트).
- [x] A.5 트랜잭션 격리: 후보별 SAVEPOINT, 후보 실패(제약/flush 포함)만 롤백·정상 후보 계속, 고아 0, 동일 배치 멱등·동일 외부 ID 중복 방지, `commit=False` 미커밋 명시(라이브 테스트).
- [x] A.6 공간 조회 구조: `app/storage/read.py` `find_stores_within` — 최신 허용 관측, WGS84 (경도,위도) 순서·미터(ST_Distance)·`ST_DWithin`, 조회 시점 목적·기간 확인, 매장 중복 제거, 출처/정책 추적, 읽기 전용. 권리 미확인은 조회 제외(저장과 별개 판정 — 저장≠표시).
- [x] A.7 리비전 재확인(003 적용 상태 실측)→additive **004** 작성(`place_observations` 상세 nullable 컬럼 11종); 001/002/003 미수정·기존 데이터 삭제 없음; 오프라인 SQL 방출 + 격리 실DB 왕복(001→004→001→004 통과)·제약/지오메트리/인덱스/ORM 검사; 사전 백업 검증 후 **개발 DB 004 적용**(downgrade·삭제 없음).
- [x] A.8 실제 `StoreStorage.store()` 포함 수용 검증: DISPLAY_ONLY/UNKNOWN 차단·최신 금지 정책 우선·만료/미래효력/데이터셋 불일치/목적 미확인 차단·후보 실패 격리·고아 0·동명 비병합·동일 배치 멱등·주소/지점명/업종/기준년월 보존·공간 조회.
- [x] 커밋·develop 푸시·원격 HEAD 일치 확인 — 커밋 `e203e54`, `origin/develop` 푸시 완료, 원격 `e203e54…`=로컬 HEAD 일치(HANDOFF §S·본 문서 커밋 기록).

## 결정·제약 기록

- 정책 선택: 현재 시점(처리 시각) 적용 버전을 먼저 확정하고 목적별 판정; 유사 적용 정책(버전/범위) 다수면 모호성 차단; 만료·미래효력 정책은 권한 근거 아님; 수집 시각(collected_at)으로 만료를 우회하지 않음.
- 후보 게이트와 서버 정책은 별개 판정이며 둘 다 통과해야 저장.
- `stdrYm`은 원시 월 문자열 보존(임의 일자 변환 금지). 공급업체 코드가 서비스 분류로 자동 확정되지 않음(서비스 업종·공식 코드목록 미확정 — 후속).
- 구현 중 발견(기록·결정 필요): 현행 003 물리 `data_usage_policy_purposes`는 정책 버전당 목적 행 1개(PK=`policy_id`) — STORAGE·SERVICE_DISPLAY 동시 허용 불가; 버전 분리 운용 또는 별도 스키마 결정(003/004 미수정).
- 실제 API 호출/실데이터 저장은 PART B/C 권한·좌표·예산 승인 경계에 따름. 현재 0회. 저장 게이트 실호출·읽기 투영 라이브 검증은 합성/개발 스코프.

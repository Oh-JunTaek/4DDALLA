# 4 DDALLA — LONG-RUN-01 진행 관리 (2026-12-01)

- Related directive: LONG-RUN-01 (StoreDiscovery 완성 → 공단 실API 연동 → 서현역 POC → 수집 실행기/조회 API → SourceDiscovery 최초 구현)
- 기준 로컬 develop HEAD: `8bf7b62`(트래커 기준선 `a614ce2` 이후 PART A·PART B·PART D 커밋 추가 — 하단 커밋 기록 참조; `origin/develop` 푸시·원격 일치 확인)
- 원칙: PART별 실제 코드·테스트·검증 후 개별 로컬 커밋 + `origin develop` 일반 푸시. 미실행/차단 항목은 완료로 표시하지 않는다. 키·실데이터 원본은 문서·Git·로그에 비기록.

## PART 상태

| PART | 목표 | 상태 |
|---|---|---|
| A | P2-STORE-06B 미완료 구현·검증 (계약 확장·이중 저장 게이트·정책선택 수정·트랜잭션 격리·공간 조회·004) | COMPLETE (커밋 `e203e54`·develop 푸시·원격 일치) |
| B | P2-STORE-07 공단 실API 연동 (권한 확인·예산 관리기·smoke·어댑터 수정·공식 업종 목록) | PARTIAL (B.1 확인·B.2 근거조사·B.3/B.7 예산 관리기·배선·테스트·문서 완료; smoke 1회 client-error 중단 — 실호출/어댑터 실측/업종맵/권한 확정 잔여) |
| C | P2-STORE-08 서현역 실데이터 POC | not-started |
| D | P2-STORE-09 수집 실행기·조회 API·변경 수집 검토 | COMPLETE — 러너·읽기 전용 조회 API·표시 투영 구현·검증 (커밋 `8bf7b62`, develop 푸시·원격 일치) |
| E | P3-SOURCE-01 SourceDiscovery 최초 구현 | COMPLETE — 계약·엔진·합성 제공자·DB-free 테스트 (커밋 `e56141e`, 푸시·원격 일치 확인) |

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
- [x] 커밋·develop 푸시·원격 HEAD 일치 확인 — 커밋 `e203e54`(+트래커 정리 `6436f81`), `origin/develop` 푸시 완료, 원격 `e203e54…`=로컬 HEAD 일치(HANDOFF §S·본 문서 커밋 기록).
- [x] B.1 키 확인 — **환경 변수 존재·표시 여부만 확인, 값 비출력·비기록**(확인 시점/셸에 따라 프로세스 상속 여부 상이 — 새 프로세스·재로그인 반영 확인 필요). 실제 값 취급은 로컬·사용자 소관. **실제 API 호출 0회 유지.**
- [x] B.2 실제 데이터 이용 권한 **공식 근거 조사·기록**(§B-2 표) — 포털 API 페이지·공단 공지·법령 페이지를 조회해 표시값·출처·확인일 기록. **모든 목적 일괄 허용 아님**; 목적별 판정(레지스트리 등록·이용약관 대조)은 잔여.
- [x] B.3 POC 호출 예산 **초기 안전 제한 상수 + `HttpBudget`**(모든 시도 회계·초당 창·동시성 직렬화·예산 미설정 실물차단) + 단위 테스트.
- [x] B.7 예산 배선 — `SemasPlaceProvider(budget=…)`: 시도별 `reserve()` 실패 시 전송 0, 재시도 동일 총예산 포함, 실제 네트워크 경로 예산 미설정 시 구조화 거부. 경계 테스트 포함. (독립 계층이라 다른 실제 호출자도 동일 관리기 사용 원칙)
- [ ] B.4 최초 Smoke Test — **1회 시도·중단**(2026-12-01, 예산 1/100 사용): HTTP 4xx 계열 client error(세부 상태 미구분 — 전송 계층 정규화), 원시 응답 없음 → 규칙(키/권한/서버 오류 시 즉시 중단)에 따라 추가 호출·재시도 없음. 키 존재 여부 세션 의존이라 재현 조건 기록.
- [x] B.5 실응답 기반 어댑터 수정 — 미실행(유효한 실응답 미획득; 합성 픽스처 유지·실측 시 갱신)
- [x] B.6 공식 업종 목록 조회·서비스 분류 연결 — 미실행(B.4 중단 영향)
- [x] B 커밋·푸시 — `876c85c` (`origin/develop` 푸시·원격 일치).

## PART D — 세부 완료 조건 / 진행

- [x] D 사전 확인: AGENTS·HANDOFF·LONG-RUN-01·엔진/데이터 계약·공식 가이드·실제 Git/DB(개발 rev 004)·Docker 컨테이너 상태 대조.
- [x] D.1/D.2 수집 실행기: `app/discovery/runner.py` `Pipeline` — 입력→공급자 레지스트리→검색→저장→보고 단계 분리, 경계 실패 구조화 보고(비밀정보·원본 비기록); CLI `python -m app.discovery` 기본 dry-run, `--real-call` 예산 필수(미설정 시 호출 0 거부), `--store`는 실호출 필요. 자동 스케줄·웹 요청 트리거 없음(로컬/배치 진입점).
- [x] D.3 조회 API: `app/stores_api.py` 읽기 전용 `/api/v1/stores`·`/api/v1/stores/{store_id}`; 제품 반경 800/1000 외 422, limit 1..200; 조회 시점 SERVICE_DISPLAY 게이트; 내부 정책 세부·원본·계보 비노출; 사용자 할인 지도에 비공개(개발/운영 검증용, '할인 중' 등 행사 표현 없음).
- [x] 표시 투영: `get_store_view`(지정 매장)·`find_stores_within`(반경·거리순, 중복 제거) — 권한 확인 최신 관측 기준, 저장 게이트와 별개.
- [x] 커밋 `8bf7b62`(+푸시·원격 일치), ruff clean, DB-free 309 passed·19 skipped, 라이브 326 passed·2 skipped·실패 0.

## PART E — 세부 완료 조건 / 진행

- [x] E 사전 확인: AGENTS·HANDOFF·LONG-RUN-01·ENGINE_SPEC(§4)·ARCHITECTURE·DECISIONS(OPEN-005)·실제 Git 상태 대조.
- [x] E.1 계약·인터페이스: `app/discovery/source_contracts.py` — `SourceDiscoveryInput`(매장/브랜드 내부 ID·권한 확보 용어·기존 공식 링크·검색 예산)·`SourceCandidate`/`SourceDiscoveryResult`·`SourceSearchPage`·`SourceSearchProvider`; 공유 Enum(`SourceIdentityStatus`·`CollectionPermissionStatus`) 재사용. 실제 검색 공급자·네트워크·크롤·OCR/LLM·유료 연동·영속화 없음(OPEN-005).
- [x] E.2 엔진: `app/discovery/source_discovery.py` `SourceDiscovery` — 레지스트리 키 검증, 용어 기반 검색, URL 안전성 스크리닝, 같은 제목 충돌/정확 URL 중복 플래그(병합 없음), 공식성 자동 판정 금지(기본 `REVIEW_REQUIRED`; 순위·유사도·모델 신뢰도는 비증거), `ALLOWED` 자동 가정 금지·미확인 플래그, 제공자 계약·식별 게이트, 오류 구조화 이슈(메시지 비노출), 예산은 공급자 소유.
- [x] E.3 합성 제공자 + DB-free 테스트: `SyntheticSourceSearchProvider`, `tests/test_source_discovery.py` — 네트워크·무작위·파일 없음.
- [x] 검증: 변경 파일 ruff clean·format clean; DB-free 336 passed·19 skipped, 라이브 353 passed·2 skipped·실패 0.
- [x] 커밋 `e56141e` — 푸시·원격 일치.

## 커밋 기록 (develop, 2026-12-01)

- PART A: `e203e54`(구현·검증) + `6436f81`(트래커 정리) — 푸시·원격 일치.
- PART B: `876c85c`(예산 관리기·배선·테스트) + `d3129e4`(smoke 결과·권한 근거·기록) — 푸시·원격 일치.
- PART D: `8bf7b62` — 푸시·원격 일치.
- PART E: `e56141e` — 푸시·원격 일치.
- PART C: 미착수(좌표 공식 근거·키·예산 99 잔여 등 선행 조건).

## B-2 — 실제 데이터 이용 권한: 공식 근거 기록 (2026-12-01 조사)

조사 출처(조회 확인): 공공데이터포털 데이터 15012005 상세·오픈API 페이지 `https://www.data.go.kr/data/15012005/openapi.do`, 공단 공지(`bigdata.sbiz.or.kr`·`sg.sbiz.or.kr`), 공단 법령 페이지. 제공=소상공인시장진흥공단(AI빅데이터실). 값은 변동 가능 — 레지스트리 등록 시 재확인.

공식 표시값(1차):
- 이용허락범위: **이용허락범위 제한 없음** / 비용: 무료 / 심의: 개발·운영 자동승인(운영은 활용사례 등록 시 트래픽 증대 신청).
- API 페이지: 신청가능 트래픽 **개발계정 10,000**(변동 가능 고지), 업데이트 주기 '실시간' 표기.
- 별도 파일데이터(15083033, 20260930): 보유근거=소상공인 보호 및 지원에 관한 법률 제13조, 업데이트 주기 '분기', 차기 등록 예정 2027-01-31.
- 데이터 출처 안내: 국세청/카드사 기반 / 업종분류: 표준산업분류 기반 대분류 10·중분류 75·소분류 247(10차).

목적별 잠정 판정 — **일괄 허용 아님·코딩 에이전트 확정 아님**:
- API 수집/일시 파싱: 공개 API 절차(활용신청·키 발급은 사용자 소관) 전제.
- 자체 DB 저장·내부 검색·서비스 표시: '이용허락범위 제한 없음' 표시가 1차 근거이나 **목적별 정책 행 등록 + 이용약관 대조**로 확정.
- 가공/타 데이터 결합: 산출물 권리·출처 표시 조건 확인 필요.
- 상업적 활용: 이용 조건·제3자 권리 확인 필요.
- 재배포: 별도 확인 필요.
- 외부 AI 전송: 이 업무에서 계속 금지(별도 목적 행·승인 전 어떤 경로도 없음).
- 주의: 레코드에 개인정보·제3자 권리가 포함될 가능성(출처 특성) — 저장·표시·로그에서 필드 수준 주의, 민감 필드 기본 비저장/비표시 검토. 실제 레코드 권리 상태 **미확정** → 영구 저장은 레지스트리 등록·대조 전 차단 유지.


## 결정·제약 기록

- 정책 선택: 현재 시점(처리 시각) 적용 버전을 먼저 확정하고 목적별 판정; 유사 적용 정책(버전/범위) 다수면 모호성 차단; 만료·미래효력 정책은 권한 근거 아님; 수집 시각(collected_at)으로 만료를 우회하지 않음.
- 후보 게이트와 서버 정책은 별개 판정이며 둘 다 통과해야 저장.
- `stdrYm`은 원시 월 문자열 보존(임의 일자 변환 금지). 공급업체 코드가 서비스 분류로 자동 확정되지 않음(서비스 업종·공식 코드목록 미확정 — 후속).
- 구현 중 발견(기록·결정 필요): 현행 003 물리 `data_usage_policy_purposes`는 정책 버전당 목적 행 1개(PK=`policy_id`) — STORAGE·SERVICE_DISPLAY 동시 허용 불가; 버전 분리 운용 또는 별도 스키마 결정(003/004 미수정).
- 실제 공단 API 호출은 PART B/C 권한·좌표·예산 승인 경계에 따름 — PART B.4 smoke 1회(2026-12-01, HTTP 4xx 계열 client error로 즉시 중단, 데이터 미획득, 예산 1/100 사용·잔여 99), 실데이터 저장 0회. 저장 게이트 실호출·읽기 투영 라이브 검증은 합성/개발 스코프.

# 4 DDALLA — Session Handoff

- Status: HANDOFF v44 (2026-12-06 — SOURCE-POC-02-PREP; 이전 v43: 2026-12-05 — BRAND-03A · BRAND-02B · BRAND-02A · GEO-HOTFIX-01 · CI-HOTFIX-01·EXAONE-POC-01·FRANCHISE-COLLECTION-01 / 이전 v36: 2026-12-02 LONG-RUN-09 — PART A 운영 경계 보완·B 로컬 추출 어댑터·C OCR 경계·D 합성 평가 1회·E 추출 잡 실행기 / 이전 v35: 2026-12-02 LONG-RUN-08 — PART A rev 008·B 등록/검수·C HTTP transport·D 수집 워커 어댑터, 로컬/격리 검증 / 이전 v34: 2026-12-02 LONG-RUN-07 — 영속화·큐·개발 공개 API / 이전 누적: v33 — v32 누적·2026-12-01 LONG-RUN-02 PART A — 정책 목적 복합키·공통 정책 판정·조회 정합성·개발 모드 게이트·Alembic 005(격리·백업·복원 검증·개발 DB 005 적용·푸시) / 2026-12-01 LONG-RUN-01 PART A — 후보 계약 확장·이중 저장 게이트·정책 선택 수정·후보별 SAVEPOINT 격리·공간 조회·Alembic 004·개발 DB 004 적용·develop 푸시 / P1-DB-02B 라이브 검증·마무리 완료·로컬 커밋 / P1-DB-HARDEN-01 로컬 완료(8edd333·c3fd0e6·1a438e5 등) / P1-DB-HARDEN-02 안정화 항목 로컬 완료(77140e0·4dcf7ae)·기본 검증 통과 / 2026-11-19 Engine 접속 회복→라이브 부분 재검증(§G), 잔여 항목 보류 / P1-DATA-01 물리 모델 설계 초안(9cdd1bd) → **1차 도메인 스키마 구현(2026-11-21, 로컬·미적용, §M**: ORM+002 작성·구현 검사 통과·라이브/적용 미실행) / 2026-11-22 검증 라운드(§N: P0 페이즈 단언·PostGIS 전제·공간 인덱스 정합·가드레 단위 테스트) / 2026-11-23~26 최종 실DB 검증: 조건부 브리지 피어 게이트 승인·구현·단위 검증 통과 → 11-25 라이브 격리 왕복·통합 테스트·사전 게이트·백업·**002 적용·사후 검증 전부 통과(rev 002)** → 11-26 말미 Engine 재단절(플래핑)로 컨테이너·health 재확인 미완(데이터 불변) / P2-STORE-01(2026-11-27) StoreDiscovery 계약·공급자 인터페이스·실행 로직·합성 공급자·DB-free 테스트 44건 로컬 구현 — 물리 스키마·실제 공급자 연동 없음(별도 승인 사안) / P2-STORE-02(2026-11-28) 페이지네이션 안전성(토큰 추적·반복/순환 감지·명시 예산)·개별 매장 provider_id 검증·상태 판정 정합 + 회귀 테스트 — 물리 스키마·실제 공급자 연동 없음(별도 승인 사안) / P2-STORE-03(2026-11-28) 실행 상태 판정 수정(PARTIAL/FAILED 분리·유효 페이지 기준) + 공급자 조사·연동 타당성 평가 문서 작성(공식 문서 중심·다수 미확인 표기) — 공급자 미확정·실제 연동/키/크롤 없음 / P2-STORE-04(2026-11-28) 공급자 선정 확정 근거·공식 API 기술 명세 조사·데이터 이용 정책 준비·업종 매핑 초안·어댑터/물리모델/갱신정책/POC 설계 문서화 + DECISIONS OPEN-001 승인 기록 — 실제 호출·키 발급·계정·다운로드·신규 DDL/ORM 없음 / 원격 push·main 병합·배포는 사용자 승인 대기)
- **v44 (2026-12-06, SOURCE-POC-02-PREP):** Gong Cha·Hollys·KFC의 브랜드 이벤트 채널 후보 3개를 기존 Source Registry와 Source CLI 경계에 연결하는 실행 계획을 마련했다. 세 URL은 모두 정적 URL 안전성 검사를 통과했지만, 이는 공식성·수집 권한·이용약관·페이지 내용의 검증이 아니다. 이 단계에서는 소스 등록, DB 쓰기, 외부 HTTP/DNS 요청, OCR/LLM, 페이지 파싱을 하지 않았다. Gong Cha를 첫 번째 라이브 후보로 두되, CLI의 `collect-once`는 합성 fetcher만 제공하므로 실제 수집에는 별도 승인된 fetcher가 필요하다. 20회·동시성 1 한도는 실행 어댑터에서 `HttpBudget(total_calls=20, max_calls_per_second=1, max_concurrent=1)`로, 응답 크기는 요청별 상한과 `HttpContentFetcher`의 `max_decompressed_bytes`를 모두 1,000,000으로 명시해야 한다. 현재 `collect-once`의 기본 단일 요청 예산은 1이고 HTTP transport의 압축 해제 기본값은 5,000,000이므로 그대로 사용하지 않는다. 검증: 정적 URL 검사 3/3 통과, `test_source_poc_cli.py` 3 passed, `test_source_poc.py` 4 skipped(DATABASE_URL 미설정), 관련 DB-free suite 통과. 실제 페이지·약관·수집 권한은 미검증 상태로 남긴다.
- **v43 (2026-12-05, BRAND-03B-PREP):** review exports are now protected from overwrite by default; destinations must stay inside the Git-ignored `brand-review/` directory; CSV formula prefixes are neutralized; and a data-usage/data-rights notice is printed before detailed files are created. `review_links.py` adds a read-only parser and store/brand linkage plan that blocks approvals without official evidence or store UUID validation and rejects competing brand approvals; existing `stores.brand_id` connections are preserved. `scripts/brand_review_plan.py` performs the read-only checks and prints aggregate counts only. No database write, migration, external collection, OCR, LLM, or SEMAS call occurred; existing review files were preserved.
- **v42 (2026-12-05, BRAND-03A):** 기존 사전과 읽기 전용 스캔을 유지한 채 로컬 운영자 검수 계층을 추가했다. 사전의 `UNVERIFIED` 상태와 매장 소속 승인 상태를 분리하고, 단일 브랜드 일치도 자동 확정하지 않은 `PENDING` 후보로 남겼다. 업종 불일치는 경고로만 표시하며 행을 삭제하거나 자동 확정하지 않는다. `build_review_records`는 매장이 관측한 업종과 사전의 업종을 비교하고, 오류 없이 미확인 상태를 유지한다. `scripts/brand_scan.py`는 `--review-export` 지정 시에만 로컬 CSV/HTML 검수 시트를 생성하며, 매장 이름·별칭·식별자를 표준출력이나 모델 컨텍스트에 내보내지 않는다. 실제 800m 스캔에서 14개의 후보 레코드를 로컬 파일로 만들었고, 생성 파일은 `brand-review/` 아래에 있어 Git에 포함되지 않는다. DB 쓰기·마이그레이션·외부 수집·OCR/LLM 호출은 없었다.
- **v37 (2026-12-03, CI-HOTFIX-01 + EXAONE-POC-01 + FRANCHISE-COLLECTION-01):** `requirements.txt`에 `Pillow==13.0.0`을 명시해 CI의 `tests/test_rapid_ocr.py` `ModuleNotFoundError: PIL`을 수정하고, 깨끗한 venv에서 requirements 전체 설치 후 RapidOCR 테스트 4건 통과를 확인했다. 선택적 의존성(`rapidocr`·`onnxruntime`)은 기존처럼 기본 설치 목록에 넣지 않았다. 배치형 EXAONE 어댑터와 합성 평가 스크립트, 비상업/데이터 권리 검토 문서, 프랜차이즈 단위 수집 설계 문서를 추가했다. 아래 §AA 참조.
- **v41 (2026-12-05, BRAND-02B):** 31개 브랜드로 편집상 초기 사전을 만들고, 현재 observation scan에 연결했다. 모든 항목은 공식 확인 전 상태를 명시적으로 `UNVERIFIED`로 표시했다. 1km 결과들은 사전 후보 15개 매장·7개 목록 브랜드, 토큰 후보와의 중복 9개, 사전에서만 추가된 6개 매장이었다. 실제 매장명·주소·개별 식별자는 출력하거나 문서화하지 않았다.
- **v40 (2026-12-05, BRAND-02A):** `rank_brand_candidates`의 식별자 계약을 바로잡았다. 병합 그룹에서 세그먼트 길이를 `store_ids`로 반환하던 동작을 제거하고 실제 매장 식별자를 보존·병합했으며, `store_count`는 고유 식별자 수로 계산한다. 정수 변환으로 UUID를 폐기하던 `backend_store_ids` 경로도 원본 문자열을 그대로 유지하도록 바꿨다. 별도로 운영자용 `BrandDictionaryEntry`와 `find_brand_dictionary_matches`를 추가해, 대소문자·구분 기호·정규 표기 변형을 토큰 경계에서 비교하고 단일 지점 후보 및 복수 브랜드 일치 후보를 수동 검토 상태로 반환한다. 실제 브랜드 사전은 아직 구축하지 않았고, 신규 동작은 합성 사전·매장 데이터로만 검증했다.
- **v39 (2026-12-05, GEO-HOTFIX-01):** 확인된 GIS 결함을 수정했다. 브랜드 스캔은 이전에 `POINT` geometry에 `ST_DWithin`을 직접 적용해 800/1000을 도(degree) 단위 평면 거리처럼 비교하고 있었다. 현재 경로는 `geography(Point,4326)`으로 명시적 형변환한 뒤 같은 `ST_DWithin`을 사용해 미터 단위 거리로 비교하며, 이는 기존 `app/storage/read.py`의 읽기 경로와 동일한 방식이다. 스캔 기준점도 실제 수집 기준이 문서화된 위도 37.3851167 / 경도 127.1232944로 정렬했다. 재실행 결과 800m는 전체 3,139개·서비스 대상 706개·후보 그룹 14개, 1km는 전체 3,755개·서비스 대상 900개·후보 그룹 24개로 나타났다. 후보 그룹 수치는 브랜드 확정이 아니라 검토용 집계이며, DB 쓰기는 없었다. `ruff check .` 통과 및 DB-free `524 passed, 42 skipped`를 확인했다.
- **v38 (2026-12-03, BRAND-01-FINAL):** observation 기반 후보 탐색을 기존 테이블에 연결했다. `stores`에는 표시명이 없고 `place_observations.display_name`·공급자 업종 코드가 사실 기준이므로, 새 관찰 기반 경로가 관찰 행의 최신값을 매장당 하나로 선택하고 기존 토큰 그룹화를 그대로 재사용했다. 실제 조회에서는 `stores.id`가 UUID임을 확인해 후보 레코드의 backend store 식별자를 정수에서 문자열로 맞췄다. 당시 800m/1km 실행에서는 전체 매장 3,755, 서비스 대상 900, 후보 그룹 24, 후보 매장 57, 복수 그룹 0, 미식별 서비스 843이었다. 이 수치는 당시 스캔의 후보 검토 자료이며, GEO-HOTFIX-01에서 정정된 반경 계산 이전의 값이다. 마크다운 문서와 실행 스크립트만 추가했고 기존 DB·브랜드 데이터는 변경하지 않았다.
- **v33 verification:** DB-free suite `463 passed, 29 skipped, 0 failed`; actual PostgreSQL suite `490 passed, 2 skipped, 0 failed`. Ruff on `app`/`tests`/`scripts` and format checks on the new/changed Python files passed. No Alembic revision, DDL, ORM mutation, or live collection was added. Published projection was exercised only with synthetic UUIDs; no store is represented as actually discounted.
- **v35 (2026-12-02, LONG-RUN-08):** PART A의 권위 상태 재검사·원자적 발행(rev 008)을 확인했고, B의 공식 출처 등록/검수 경계, C의 allow-list HTTP transport와 `SourceMonitor.observe_response`, D의 단일 실행 collection worker를 추가했다. **verification:** DB-free suite `487 passed, 36 skipped, 0 failed`; 실제 PostgreSQL 포함 전체 suite `521 passed, 2 skipped, 0 failed`; Ruff `app`/`tests`/`scripts`와 대상 포맷 검사 통과. Alembic head `008`이며 개발 DB의 기존 데이터는 `stores=3,755`, `publication_records=0`으로 보존됐다. loopback 테스트 서버와 합성 fetcher만 사용했고 실제 외부 웹사이트·DNS·공급자·OCR/LLM 호출은 없었다. 스케줄러·영구 워커 프로세스·실공급자 연동은 이 구현에 포함하지 않는다.
- **v36 (2026-12-02, LONG-RUN-09 PART A 마무리·B·C·D·E):** `StructuredExtractionModel`용 로컬 Ollama 어댑터(`app/promotion/ollama_extractor.py` — 루프백 목적지 강제·`format:json`·문서/OCR 텍스트를 지시가 아닌 증거로 취급), OCR 경계(`asset_store.py`·`ocr.py` — 자산 SHA-256 재검증, BBox를 갖는 프래그먼트, 테스트용 실행기 주입, 실제 바이너리 미설치로 실 OCR 실행은 하지 않음), `promotion.extract` 실행기(`extraction_worker.py` — lease/attempt 소유권 재검사, 공급자 오류 매핑, 검증기 통과분 revision 저장, 공개 상태는 변경하지 않음)를 추가했다. PART A의 `resolve_source_purposes`·`execution_key`·`asset_hashes`도 함께 마무리했다. 합성 20케이스 텍스트 평가를 실제 로컬 모델로 1회 실행한 결과는 다음과 같으며, 이는 성능 주장이 아니라 계약 준수 스냅샷이다: 모델 응답까지 도달한 13건 중 11건이 기대 분류와 일치했고, 2건(`sale_price_only`, `prompt_injection`)은 `NON_PROMOTION`으로 보수적으로 응답했으며, 나머지 7건은 응답 이전 요청 경계에서 실패(`extraction.model_request_failed`, 각 22.3–22.6초)해 내용 정확도 분모에서 제외해야 한다. 완료 13건 중 8건에서는 동일 후보 항목이 2–3건씩 중복 출력되어 검증 단계의 명시적 중복 제거 규칙이 필요함을 확인했다(자동 병합은 구현하지 않음). **verification:** DB-free suite `497 passed, 37 skipped, 0 failed`; PostgreSQL 포함 전체 `532 passed, 2 skipped, 0 failed`; `ruff check app tests` 통과. Alembic head는 `009`이며 001–008은 수정하지 않았고, 공개 데이터에는 변화가 없다. loopback 모델과 합성 자료만 사용했으며 외부 웹사이트·유료 API·외부 AI 전송은 없었다.
- **v34 verification:** 최종 전체 suite는 실제 PostgreSQL 포함 `506 passed, 2 skipped, 0 failed`(동일 코드의 DB-free 실행에서는 30 skipped)이며, Ruff `app`/`tests`/`scripts`와 대상 파일 포맷 검사가 통과했다. Alembic head `007`; 합성 통합 테스트의 임시 행은 rollback으로 정리되어 `publication_records`·`sources`·`extraction_runs`·`collection_jobs` 모두 0건이다. 개발 DB의 기존 데이터는 이 작업에서도 보존되어 `stores=3,755`, `place_observations=6,894`이고, 새 공개 기록은 0건이다.
- 2026-12-02 LONG-RUN-04: PART A — 개발 DB를 읽기 전용으로 재집계해 `stores=3,755`, `provider_place_refs=3,755`, `place_observations=6,894`를 확인했다. 6,555는 현재 어떤 지표와도 재현되지 않아 사용하지 않았다. 800/1,000 m 고유 매장은 각각 3,139/3,755이고, 공급자 외부 중복은 0이었다. 대상 업종은 확인된 `I2`·`I21201`·`I20501`만 별도 읽기로 분류했다. 집계는 관측 행 기준 297/13이며, 고유 매장은 카페 166·베이커리 7이고, `I2`는 900개 매장을 포함한다(총 3,755개 중 비-`I2` 2,855개 제외).
- 2026-12-02 LONG-RUN-04: PART A — `resolve_purpose`가 동일 범위·버전의 복수 정책 행을 만나면 계속 모호성으로 차단한다. `resolve_provider_purpose`를 추가해 COLLECTION과 STORAGE를 별도 판정하고, 실제 수집 경로는 두 권한을 모두 확인한 뒤에만 `STORE_ALLOWED`를 주입한다. 공급자 dry-run 파일은 공급자가 없을 때 정책을 조회하던 치명적 오류를 고쳤고, 배치 CLI는 부분 성공(2)을 완전 실패(1)와 구분한다.
- 2026-12-02 LONG-RUN-04: PART B — `SOURCE_DISCOVERY`는 검색결과에 `discovered_by_provider_id`를 추가하고 `channel_hint`를 optional metadata로 기록했지만, 공식성·채널 분류의 판정으로 삼지 않았다. `service_scope`로 확인된 코드만 읽기로 분류했으며, 외부 검색은 호출하지 않았다. OPEN-005는 공급자 미선정 상태로 유지하고 `Docs/OPEN-005-search-provider.md`에 대표 후보와 공식 자료를 비교했다.
- 2026-12-02 LONG-RUN-04: PART C — `app/discovery/source_monitor.py` 신규. `SourceMonitorInput`은 source/store/brand, URL, 채널 단서, 별도 공식성·수집권한, method, 이전 상태, 예산을 받는다. `SourceMonitorResult`는 status, change type, content hash, asset hashes, 관측 시각, 후속 추출 필요 여부와 stable content reference를 반환한다. 게이트 실패 시 fetch 없이 `RESTRICTED`가 되고, 일반 내용 변경은 `NEW`/`UPDATED`/`ASSET_UPDATED`, 반복 미변경은 `UNCHANGED`로 판정한다. HTTP/공급자 오류는 `FAILED`이며 `MISSING_FROM_LIST`로 승격하지 않는다. 정규화 텍스트와 SHA-256 해시는 결정적이며, 실제 웹 전송은 하지 않고 합성 transport만 사용한다.
- 갱신: 2026-12-02 — LONG-RUN-04 검증 결과 — 전체 DB-free suite 402 passed, 29 skipped (실패 0); 실제 PostgreSQL을 포함한 전체 suite는 429 passed, 2 skipped (실패 0); 관련 integration은 `test_store_storage.py` 42 passed, `test_source_pipeline_integration.py` 1 passed. 변경 파일 대상 Ruff 통과이며, 관련 없는 기존 파일의 포맷 차이는 이번 범위에서 강제 재작성하지 않았다. 새 Alembic revision·스키마·ORM 변경 없음. SourceMonitor는 실제 네트워크를 호출하지 않는다.
- 예산: 이 티켓은 SEMAS 호출을 하지 않아 기존 HTTP ledger `used=29`를 그대로 유지했다. 새 공급자 가입·키 발급·별도 수집·다운로드도 없다.
- Git/데이터 경계: 이 티켓의 각 PART는 별도 커밋으로 분리하고, 검증 후 `origin/develop` 일반 푸시만 한다. 실제 매장명·주소·외부 ID는 이 문서와 커밋 기록에 남기지 않았다.
- 원칙: 짧고 정확한 사실만 기록. 확인되지 않은 정보는 `미확인`으로 표기. API 키·비밀정보·개인정보 기록 금지. 실제 Git 상태와 다르면 실제 상태를 재확인하고 차이를 보고한다.
- 현재 상태(2026-11-30 기준 이 문서가 아는 사실만): HEAD 이후 2026-12-01 PART A 커밋(§S·LONG-RUN-01) — 이 세션 푸시는 `origin develop` 일반 푸시(승인 티켓 범위·검증 통과 후), 원격 계보 관련 이 문서가 아는 한 원격 쓰기 주체·시점 이슈는 위 §C·§I의 과거 관측 기록이며, 신규 변경은 본 티켓 승인 범위. P1-DATA-01 = 로컬 구현·오프라인 검증 + **2026-11-25 라이브 확정: 격리 왕복·통합 테스트·사전 게이트·백업·002 적용·사후 검증 전부 통과** — 개발 DB rev **002**, 도메인 6테이블·단일 GiST 인덱스·FK/CHECK 개수·ORM 메타데이터 부분집합 확인, 데이터 카운트 무변경(관측 차원: alembic_version=1·spatial_ref_sys=8,500). 11-26 말미 Engine 재단절(플래핑)로 **컨테이너 상태·health 재확인만 미완**(데이터·볼륨 불변; 적용 검증엔 영향 없음 — 적용·검증은 연결 안정 시점에 수행·확인됨). 2026-11-27 P2-STORE-01 로컬 구현(계약·공급자 인터페이스·실행 로직·합성 공급자·DB-free 44건, 물리 스키마·실제 공급자 연동 없음). 2026-11-28 P2-STORE-02 로컬 구현: 페이지네이션 안전장치(토큰 반복/순환 감지·명시적 호출 예산)·개별 매장 `provider_id` 검증·상태 판정표 정합(예산 소진·후속 페이지 실패 시 기존 확보 후보 유지). 2026-11-28 P2-STORE-03: 실행 상태 판정 수정(요청 범위 완료와 유효 페이지 확보 분리 — 유효 페이지 0·정상 완료 0·실패/미완료 존재 시 FAILED, 정상 완료 범위/유효 페이지 존재 + 일부 미완료 시 PARTIAL, 빈 유효 페이지는 정상 처리로 계상) + 공급자 조사·연동 타당성 문서 작성(공급자 미확정; 실제 연동/키/크롤 없음). 2026-11-28 P2-STORE-04: 공급자 선정 확정 근거·공식 API 기술 명세 조사(공공데이터포털 공식 페이지 조회)·데이터 이용 정책 준비·업종 매핑 초안·어댑터/물리모델/갱신정책/POC 설계 문서화 + DECISIONS OPEN-001 승인 기록 — 실제 호출·키 발급·계정·다운로드·신규 DDL/ORM 없음. **2026-11-30 P2-STORE-05/06(이 티켓):** 공식 가이드 텍스트 확보(명세 우선 근거)·어댑터 정합·저장 기반은 격리 실DB(001→003→001→003 통과)·개발 DB 003 적용(rev 002→003 추가형, 백업 2종 검증 — §S). 재검증: `pytest -q` **205 passed, 8 skipped**, Ruff 통과.
- 2026-12-01 PART A(LONG-RUN-01): 후보 계약 확장(지점명·도로명/지번주소·업종 대/중/소·건물·층/호·공급자 기준년월·데이터셋·실제 수집 시각; 선택 누락 NULL, 기준년월 비변환)·이중 저장 게이트(후보 `DataUseRights` + 서버 정본 정책)·정책 선택 수정(현재 시점 적용 버전·범위 명확화·모호/만료/미래효력/목적 미확인 차단·과거 수집 시각 우회 금지)·후보별 SAVEPOINT 격리(flush/제약/권한 소실 → 후보 단위 롤백·고아 0·UNIQUE 충돌 격리)·읽기 전용 공간 조회(`app/storage/read.py`: 권한 확인된 최신 관측·WGS84 (경도,위도)·미터·조회 시점 `SERVICE_DISPLAY`·출처/정책 추적). Alembic **004**(additive 상세 컬럼) + 격리 실DB 왕복 통과(001→004→001→004)·라이브 전체 **298 passed/2 skipped**·오프라인 SQL·**개발 DB 004 적용**(rev 003→004·사전 백업 검증) — 실제 호출 0회 유지. 기록은 §S·LONG-RUN-01.
- 갱신: 2026-11-30 — P2-STORE-05/06(승인 티켓): **Git 운영 규칙 변경**(§4·AGENTS.md — 검증 통과 후 `origin/develop` 일반 푸시 자동 허용, PR·main 병합/푸시·배포는 기존대로 사용자 승인, force push·reset --hard·rebase·이력 재작성·분기 자동 병합·무한 재시도 금지; 독립 커밋 + .gitignore에 `backups/`·덤프 제외). 저장 기반: ORM+**Alembic 003**(`data_providers`·`data_usage_policies`+목적별 결정·`provider_place_refs`·`place_observations`; rev 001/002 미수정·기존 데이터 삭제 없음)·공단 place 어댑터(명세 정합)·저장 서비스 `app/storage/`(권리 게이트 기본 차단·외부 ID 멱등·트랜잭션·동명 비병합·미소출 비폐업)·공유 Enum 2종·설계/키/실행 메모 문서 2건. **공식 활용가이드 텍스트 확보**(우선 근거; 174,597B·sha256 `1897a163…b1836f` — 저장소 미커밋·경로 참조), 키는 `SEMAS_SERVICE_KEY`(User 스코프 SET 확인·값 비기록·현 프로세스 미반영). 검증: 격리 실DB 001→003→001→003 통과 79 passed·오프라인 SQL·라이브 포함 전체 스위트 **281 passed, 2 skipped**(스킵=옵트인 격리)·개발 DB 003 적용(rev 002→003, 사전 백업 2종 `pg_restore --list` 검증) — 실제 호출 0회. **원격 푸시: 검증·계보 확인 후 `origin develop` 완료(df17aef·f0f6b71 순차; 최종 원격 HEAD=로컬 HEAD).** 잔여: 약관/데이터셋 정책 대조·실연동 등록/호출·JSON 래퍼 실측·예산 수치·업종 맵핑·ID 체계·주소 등 계약 확장·POC.
- 다음 작업: ① (선택) Docker 재기동 시 컨테이너·health 재확인 — 적용 검증엔 불필요(완료) ② `git push origin develop` — **완료(df17aef; 원격 HEAD=로컬 HEAD 일치 확인)** ③ 공급자 전략·주력 선정 승인됨 — 잔여: 세부 이용 권한·약관 대조, 네이버 확인, 지방행정 인허가 데이터(후속 보완) 조사·활용 설계, 공공데이터 정책 확인  ④ (2026-11-30) 물리 스키마/Alembic 003·어댑터·저장 서비스 구현 + 격리 실DB·라이브·개발 DB 003 적용 완료 — 잔여: 가이드 항목별 사후 확인(JSON 래퍼 실측·예산 수치·갱신 정책 확정), 실연동 등록·호출, 약관/권한 대조 ⑤ 서현역 POC 준비(좌표 공식 근거 확보 포함) — `Docs/P2-STORE-05-adapter-notes.md` §3-§4 참조.
- 2026-12-01 PART D(LONG-RUN-01) — 수집 배치 러너 `app/discovery/runner.py`+`__main__.py`(기본 dry-run; `--real-call` 예산 필수·예산 미설정 시 호출 0 거부; `--store`는 실호출 필요)·읽기 전용 조회 API `app/stores_api.py`(`/api/v1/stores`·`/stores/{store_id}`, 제품 반경 800/1000 외 422, 조회 시점 `SERVICE_DISPLAY`·정책 세부 비노출)·표시 투영 `get_store_view`·`find_stores_within` 헬퍼 정리(`app/storage/read.py`; 저장≠표시 별개 판정). 검증: ruff clean·DB-free 309 passed·19 skipped·라이브 326 passed·2 skipped·실패 0. 커밋 `8bf7b62`·`origin/develop` 푸시·원격 일치.
- 2026-12-01 PART E(LONG-RUN-01) — SourceDiscovery 최초 구현: `app/discovery/source_contracts.py`(입력: 매장/브랜드 내부 ID·권한 확보 용어·기존 공식 링크·검색 예산; 출력: 후보 URL·공식성 증거·`SourceIdentityStatus`·`CollectionPermissionStatus`·검수 플래그)과 `app/discovery/source_discovery.py`(`SourceDiscovery` 엔진·URL 안전성 스크리닝·동명 충돌/정확 URL 중복 플래그·공식성 자동 판정 금지·권한 자동 가정 금지·제공자 계약/오류 게이트). 실제 검색 공급자·네트워크·크롤·영속화 없음(OPEN-005). 검증: ruff clean·DB-free 336 passed·19 skipped·라이브 353 passed·2 skipped·실패 0. 커밋 `e56141e`, `origin/develop` 푸시·원격 일치.
- 2026-12-01 LONG-RUN-02 PART A — 데이터 이용 정책: `DataSourcePolicyPurpose(policy_id, purpose)` 복합 기본키(버전당 복수 목적 등록·동일 목적 중복 방지·기존 보존)+신규 Alembic 005(001~004 미수정; 격리 왕복·오프라인 SQL·사전 백업·스크래치 복원 검증 후 개발 DB 004→005 적용·푸시). 공통 판정 `app/storage/policy.py`(공급자 ACTIVE·데이터셋 범위·적용창·목적별 결정·모호성 — 저장/조회 공유, 과거 버전 회귀 금지) + `read.py` 재작성(허용 최신 관측·동일 시각 결정적 선택·권리 없는 관측 혼입 방지·업종 필터/중복 제거를 개수 제한보다 먼저·정책 세부는 엣지에서 비노출) + 개발/운영 조회 API 기본 비노출(명시 `4DDALLA_STORES_API_ENABLED=1`). 검증: 변경 파일 ruff clean·포맷 clean; DB-free 338 passed/26 skipped; 라이브 362 passed/2 skipped/실패 0. 커밋 `9e56c11`(구현)·`0ea9cd9`(문서), `origin/develop` 푸시 — 원격 일치 확인. B·D 세부는 아래 불릿 및 `Docs/LONG-RUN-02.md` 참조.
- 2026-12-01 LONG-RUN-02 PART B — 실호출 진단 보강: `ProviderExecutionError.http_status` 추가, 4xx 세분류, `serviceKey` 1회 인코딩 단일 지점 고정(커밋 `0ad0136`). 재검증 1회(최소 페이지·재시도 0) 결과 HTTP 403(`permission_error`) 수신 — 본문·URL·키 비기록, 추가 호출 중단, 누적 2/100 사용·잔여 98; 403 의미(승인/권한/정책)는 응답만으로 확정 불가. → 2026-12-02 HOTFIX-01에서 이중 인코딩 경로 수정 후 정상 응답 확보(아래 불릿).
- 2026-12-02 HOTFIX-01 — 공단 API 403 원인 조사·수정(`7044779`).

  - 진단: 값 자체를 노출하지 않는 형태 판별만 수행했다 — 설정값에 유효한 `%XX` 이스케이프가 있는지, 그리고 1회 디코딩 시 값 구성이 바뀌는지만 확인했다. 설정값 자체는 문서·로그·커밋 어디에도 남기지 않았다. 설정값이 이미 URL 인코딩된 형태라면, 매 요청마다 1회 인코딩하는 기존 경로에서 `%`가 `%25`로 다시 인코딩되어 서버가 해석하는 파라미터 값이 달라지는 경로가 있었다.
  - 수정: `_normalize_service_key` 헬퍼를 추가했다 — 값에 유효한 `%XX` 이스케이프가 있으면 1회 풀어 원시형으로 되돌리고, 전송 직전의 기존 단일 인코딩 지점에서 한 번만 인코딩한다. 원시형(포털의 `Decoding` 형)은 이전과 동일하게 1회 인코딩되며, 두 형태 모두 최종 `serviceKey` 쿼리 값은 동일해진다. 값은 어떤 오류 메시지·로그에도 남기지 않는다.
  - 실호출(별도 승인 예산): 수정 근거를 확보한 뒤, 승인된 진단 한도 5회 중 1회를 단독 진단으로 사용했다. 요청은 반경 500 m, `type=json`, `pageNo=1`, `numOfRows=10`, 카페 대/중/소 분류 코드로만 구성했으며 제품 반경 제한(800/1000 m)은 변경하지 않았다. 결과는 **HTTP 2xx, `resultCode` "00"(`NORMAL SERVICE`), `stdrYm` "202609"**, `items` 배열 3건이었다.
  - 파싱 대응: 사용자 확인 구조(최상위 `header`·`body`, `items` 배열)를 실제 응답에서 확인했고, `_split_message`가 `payload.header`/`payload.body`가 있으면 그 분리를 쓰고, 없으면 기존 계약의 `response.header`/`response.body`(내부 `{"item": [...]}`)로 폴백하도록 확장했다. 그 외 형상은 기존 원칙대로 `response_schema_invalid`로 정규화하며, 같은 응답을 이 경로로 파싱해 3건을 획득했다(저장 없이 메모리 처리).
  - 검증: 실매장 데이터 대신 동일 구조의 합성 픽스처로 새 경로와 회귀를 확인했다(빈 문자열 선택 필드 → None, 기존 페이지/일관성 검증 규칙은 그대로 유지). 변경 파일 lint/format 통과; DB-free 전체 스위트 `366 passed, 27 skipped`(기존 359 대비 +7, 신규 시험분), 실패 0. 라이브 DB 연결 시험은 이 작업에서 수행하지 않았다.
  - 통제: 호출 1회, 재시도·반복 없음, 성공 직후 종료(진단 승인 한도 5회 중 1회 사용, 잔여 미사용). 데이터 저장소 변경·마이그레이션·백업 조작 없음, 실제 매장 원문은 재저장하지 않았다(합성·비식별 데이터만). 이번 티켓 범위 내에서 커넥터 계층만 수정했다.
- 2026-12-02 LONG-RUN-03 — 수집 러너 `app/discovery/runner.py`의 공급자 레지스트리·저장 단계와 예산/페이지 정합성을 보강했다. `_build_provider_registry`는 미지원 id를 대체하지 않고, `semas`의 기본 권리는 `UNKNOWN`으로 두며 등록 정책에서 STORAGE 허용이 확인된 때만 권한을 부여한다. `_store_stage`의 조기 `skipped` 반환을 제거했고, 저장 결과는 `created`·`updated`·`unchanged`·`skipped`로 분리·집계한다.
- 2026-12-02 LONG-RUN-03 — 영구 HTTP 원장은 기존 `used` 값을 덮어쓰지 않고, cross-process lock과 `ledger disappeared/사용량 감소` guard로 초기화·역행을 막는다. 실제 SEMAS 실호출은 `--budget-ledger` 없이는 차단된다. `totalCount`가 있는 페이지의 행 수와 `totalCount`를 대조하여 짧은 중간 페이지를 정상 완료로 처리하지 않는다.
- 2026-12-02 LONG-RUN-03 — 서현역 실데이터를 반경 800 m·1,000 m로 실제 수집했다: 800 m 최초 배치에서 3,139개 매장을 새로 저장했고, 같은 배치 재실행에서는 3,139개가 `unchanged`로 유지됐다. 새 1,000 m 배치에서는 616개 신규 매장과 기존 3,139개 참조의 갱신이 발생했다. 최종 저장은 `stores=3,755`, `provider_place_refs=3,755`, `place_observations=6,894`이며, `800 m`/`1,000 m` 읽기 API는 각각 3,139/3,755개를 반환한다. 카페/베이커리 코드 집계는 관측 행 기준으로 각각 297/13건이었다.
- 2026-12-02 LONG-RUN-03 — 원장 파일은 이 작업 시작 전 이미 `used=9`였다. 지시상의 기존 3회와 불일치하지만, 원장을 재설정하지 않고 권위 값으로 보존했다. 이번 단계의 카테고리 조회와 본 수집을 포함한 추가 사용은 20회이며, 작업 종료 시 `used=29`다. 별도의 기존 데이터 삭제·덮어쓰기는 없다.
- 2026-12-02 LONG-RUN-03 — `app/discovery/source_link.py`에 `build_source_discovery_input(StoreView)`를 추가했다. 표시 권한이 확인된 `display_name`/`branch_name`만 검색 보조어로 사용하고 주소를 문맥으로 보존하며, 유효한 이름이 없으면 `None`을 반환한다. 실제 외부 검색 공급자 호출은 없다.
- 2026-12-02 LONG-RUN-03 — `Docs/FRONTEND_HANDOFF.md`를 작성했다. 현재 `/api/v1/stores` 요청/응답·800/1,000m 반경·오류·비노출 범위를 정리했고, 할인/가격/쿠폰·행사 정보는 현재 API에 포함되지 않는다. 프론트엔드 코드·디자인은 변경하지 않았다.
- 2026-12-01 LONG-RUN-02 PART D — SourceDiscovery 보강: 선택 입력 필드, 결정론적 검색계획, 선언 예산 논리 강제+예외 비전파, URL 안전성(루프백·사설·링크로컬·메타데이터·IPv6 내부·잘못된 포트; DNS/리디렉션 미사용 명시), OPEN-005 공개자료 조사, 통합 시나리오 시험 — 커밋 `7a69e78`; DB-free 46 passed, 라이브 통합 1 passed.
- 보호 대상·금지 명령: `ses1`·`Docs/draft.md` 미추적·미변경. DB 볼륨·기존 리비전·기존 데이터 접촉 없음 — 단, 2026-11-30부터 **DB 검증·구현 위한 Docker 운영 권한**: Desktop/Engine 기동 시도, 기존 `4ddalla-db` 기동, 연결 준비 확인(최대 120초 제한 대기·재시도), 기존 승인 격리·마이그레이션 검증 재개 — **조건: 기존 컨테이너 삭제·재생성 금지, 볼륨 삭제·`down -v` 금지, 데이터 임의 변경 금지, 비밀 출력 금지, 무한 재시도 금지, 작업 후 자동 종료 금지** (AGENTS.md §3). 현행 원격 권한: 검증 통과 후 `origin develop` 푸시 자동 허용(승인 티켓 범위).
- 이 문서와 실제 Git 상태가 다르면 실제 상태를 기준으로 갱신·차이 보고한다(12-01 재확인치 기준).

## S. P2-STORE-05/06 + PART A — 가이드·키 반영, 어댑터 정합, 저장 기반 구현·검증 (2026-11-30 / 2026-12-01)

- 공식 활용가이드 텍스트 확보(사용자 제공 UTF-8 변환본, 확인일 2026-11-30; 174,597B; sha256 `1897a1637a97d6f6381d7d26d8fbd7b05ee0efd4920864322c4a006174b1836f`; 표제 2026.7) → 기술 명세 우선 근거로 반영(P2-STORE-05-adapter-notes.md, semas_provider docstring·P2-STORE-04 addendum). 저장소 미커밋(사용자 제공 자료·원본 재배포 조건 별도 확인 대상).
- 확인 계약: sdsc2/storeListInRadius, `serviceKey`(URL Encode·중복 주의), `radius`(≤2000)·`cx`/`cy` WGS84·`numOfRows`(≤1000)·`pageNo`·`type`, 선택 업종 필터, 정상 `resultCode` `00`·`stdrYm` 월 기준년월, 문서상 처리 제한·기능별 일일 트래픽(합산 허가로 해석 금지), 분기별 갱신 표기. JSON 래핑·자료형: 2026-12-02 실측 확인·파서 정합 완료(최상위 `header`/`body` + `items` 배열, 가이드 대응 형태 `response.header`/`response.body` 병행) — 세부는 어댑터 메모 §1.
- 키: `SEMAS_SERVICE_KEY` 환경변수 규칙(코드엔 기본값/예시 키 없음). 2026-11-30 Windows User 스코프 **SET 확인(값 비표시)**; 프로세스 상속 여부는 확인 시점·셸에 따라 달랐음(미상속 사례 확인, 재로그인/새 프로세스 반영 확인 필요 — 값 비출력·비기록). 2026-12-01 smoke 1회 — HTTP 4xx 계열 client error로 중단(키·경로 세분류 미확인, 재시도 없음). 2026-12-02 HOTFIX-01 — 이 키의 형식이 이미 URL 인코딩된 형태일 수 있음을 확인(값 비출력; `%XX` 이스케이프 존재·1회 디코딩 시 변화만 확인)하고, 이중 인코딩 경로를 제거한 뒤 실호출 1회(HOTFIX-01 자체 한도)에서 정상 응답(HTTP 2xx·`resultCode` 00)을 확인했다.
- 구현·검증(11-30 + 12-01 PART A): `app/discovery/semas_provider.py`(+export), `app/storage/`(쓰기 서비스 + 읽기 투영), 공유 Enum 2종, ORM, Alembic 003·004. ruff 통과; DB-free+라이브 전체 스위트 라이브 기준 **298 passed·2 skipped**(스킵=옵트인 격리; DATABASE_URL 미설정 CI 조건 별도 282 passed·18 skipped 기록 유지) + 격리 실DB 001→004→001→004 통과 + 오프라인 SQL 방출 확인.
- 개발 DB 003→004 적용(승인 범위·사전조건 충족 시): 003은 rev 002→003 추가형(기존 기록), **004는 rev 003→004 추가형** — `place_observations` 상세 nullable 컬럼·기존 테이블/데이터 유지·삭제 없음. 백업 = 기존 `4ddalla-20261125.dump`(list rc=0/35) + 003 직전 현행(rc=0/62·17,485B) + 004 직전 현행(rc=0/96·32,337B, `C:\Users\wns53\AppData\Local\4DDALLA\backups\`; 로컬 전용·값 비기록).
- 읽기 경로(12-01 추가, 읽기 전용): `app/storage/read.py` `find_stores_within` — ref별 최신 허용 관측 1건, 조회 시점 `SERVICE_DISPLAY` 목적 허용·유효기간 내, WGS84 (경도, 위도) 순서 지리 인코딩·미터 거리 정렬·매장 중복 제거, 배치/수집시각/정책/출처 반환. `stores.location`은 저장 서비스가 채우지 않음(관측 중복 정본 없음).
- 예산 관리기(12-01, B.3/B.7): `app/discovery/http_budget.py` `HttpBudget` — 총량·초당(1초 창)·동시성(직렬화); `SemasPlaceProvider(budget=…)`가 시도별 예약, 예산 미설정 실물경로 구조화 거부, 재시도 동일 총예산 포함 — DB-free 단위·경계 테스트. POC 초기값 100/1·1(자체 안전 제한; 공급자 공식 한도 아님).
- Docker 운영 권한(2026-11-30): Engine 기동·기존 `4ddalla-db` 기동·연결 확인(≤120초)·승인 검증 재개 — 삭제·재생성·볼륨 삭제·`down -v`·데이터 변경·비밀 출력·무한 재시도·자동 종료 금지(AGENTS.md §3).
- 잔여: 약관/데이터셋 정책 대조, 실연동(data_providers/정책 등록·호출·예산 수치), JSON 래퍼 실측, 업종 맵핑 확정, ID 체계 확인, 서현역 POC 좌표 근거·승인, 네이버·인허가 데이터셋 조사. 운영 관찰(기록·결정 필요): 현행 003 물리에서 `data_usage_policy_purposes`는 정책 버전당 목적 행 1개(PK=`policy_id`)라 STORAGE·SERVICE_DISPLAY를 한 버전에서 동시 허용 불가 — 버전 분리 운용 또는 별도 설계 결정(003/004 미수정).
- 실호출(12-01 PART B.4): **1회 시도 → HTTP 4xx 계열 client error로 즉시 중단**(규칙: 키/권한/서버 오류 시 중단·재시도 없음; 세부 상태 미구분 — 전송 계층 정규화, 예산 1/100 사용·잔여 99 동결). 키·경로 세분류·사이트 정책 원인 미확인. 실제 상호·주소 등 원본 미획득·미저장.


## A. 프로젝트 개요

- 서비스: 4 DDALLA(사딸라) — 대한민국 음식점·카페·베이커리의 공식 할인·혜택을 발견·검증해 지도/목록으로 제공하는 반응형 웹. 최초 실증 성남시 분당구 서현역, 기본 반경 800m·선택 1km.
- 현재 단계: P0 설계 기준선 + P1 기초 계약/부트스트랩 구현 완료(로컬). GIT-REORG-01(세션 복구·Git 운영 정리) 완료. P1-DB-01 환경 진단(읽기 전용) 후 P1-DB-01B로 로컬 개발 DB(PostgreSQL 17+PostGIS 3.7) 구축 완료. 이어서 P1-DB-02(앱–DB 연결·마이그레이션 기반) 구현·로컬 커밋, P1-DB-02B로 라이브 DB 통합 테스트·Alembic 온라인 검증·마무리 완료(2026-11-16, 로컬; 엔진 재기동 포함 — 데이터 볼륨 무변경). 이후 P1-DB-HARDEN-01(코드 리뷰 후속) 지시 접수 — 읽기 전용 분석(§K) 후 ①·② 구현·검증·커밋(2026-11-17; 커밋 6121953), ③ 문서화·설정 검증까지 로컬 완료(핸드오프 v9). 2차 코드 리뷰 지시(2026-11-17)는 ① skip 조건 실제 평가화·실행 검증·스크래치 대상 검증, ② 연결 장애 503 정규화 — 로컬 구현·기본 검증·커밋 완료(8edd333·c3fd0e6; 핸드오프 v10). 라이브 DB 전건·격리 실제 실행·컨테이너 health는 Engine 접속 불가로 보류·미실행. 2026-11-18 검증 시도 — 비-DB 회귀 통과, 라이브 검증은 Engine 3회 재시도 미도달로 보류(사용자 기동 필요). 같은 날 P1-DB-HARDEN-02 안정화 항목(격리 필수 실행 보장·오류 분류 정밀화·rollback 견고성) 코드·테스트 로컬 처리·기본 검증·커밋.
- 기술 스택(설계 기준선): Frontend React + TypeScript + Vite / Backend Python + FastAPI + Pydantic / DB PostgreSQL + PostGIS / 백그라운드 PostgreSQL 작업 큐 + Python 워커. OCR·LLM·지도/장소·호스팅 공급자는 미정(DECISIONS OPEN-001~011). 개발 에이전트 OpenCode + EXAONE 2.5(런타임 OCR/LLM과 별개).

## B. 문서 기준선(유효·우선순위)

1. `AGENTS.md` — 운영/권한/Git 규칙(최상위). 문서 간 충돌 시 작업 중단·보고.
2. `Docs/HANDOFF.md` — 본 인수인계 문서.
3. `Docs/ENGINE_SPEC.md` v1.0.0 — 공통 Enum/모듈 계약. §12.1은 P1-CONTRACT-02(2026-11-14) 구현 확정 사항.
4. `Docs/PRODUCT_SPEC.md` v1.0.0(2026-11-12 보완) — 정책 P-001~P-020.
5. `Docs/ARCHITECTURE.md` v1.0.0 — 구성/서버·로컬 책임.
6. `Docs/DATA_MODEL.md` v1.0.0 — 논리 스키마 기준선. 물리 스키마는 Alembic 002(1차 도메인 6테이블)가 로컬 개발 DB에 적용·격리 검증됨(2026-11-25, §N.3); 003(P2-STORE-05 거버넌스·저장 5테이블)은 로컬 작성·DB-free 검증, 적용은 별도 승인 — 문서 자체는 계약 기준선.
7. `Docs/DECISIONS.md` v1.0.0 — ADR-001~015, 미정 OPEN-001~011.
8. `Docs/BACKLOG.md` — 골격(DRAFT), 세부 다수 `미확정`.
9. `Docs/LOCAL_DEV.md` — Windows 로컬 개발/검증 가이드(부트스트랩 범위; 2026-11-17 DB 검증 티어·현황 갱신 반영).
10. `Docs/P2-STORE-01-data-model-review.md` — P2-STORE-01 데이터 모델 검토(문서 전용·DDL/리비전 없음).

## C. 실제 Git 상태(2026-11-23 재확인)

- 로컬 커밋: 4a38fe4(GIT-REORG-01 문서)·0bc8f61·a3d1d4b(핸드오프 v4)·5fac38e(P1-DB-02)·40d38db(핸드오프 v5)·d385ddd(핸드오프 v5 계보 보정)·1a7af5a(Alembic path_separator)·65f30e3(핸드오프 v7)·6121953(P1-DB-HARDEN-01 ①·②)·2e87668(핸드오프 v8)·6c83a71(③ compose)·b216e8d(③ LOCAL_DEV)·284150f(핸드오프 v9)·8edd333(2차 리뷰 ② 소스)·c3fd0e6(2차 리뷰 ①·테스트)·1a438e5(핸드오프 v10)·59fe67b(핸드오프 v11)·77140e0(P1-DB-HARDEN-02 ② 소스)·4dcf7ae(P1-DB-HARDEN-02 ①·테스트)·b1e2db0(핸드오프 v12)·2ed9b31(핸드오프 v11-18 정정)·50738e3(핸드오프 v12 수치 정정)·9cdd1bd(P1-DATA-01 설계 초안·v13)·b325b30(P1-DATA-01 리뷰 후속)·9d065dc·d39aa84·1814507(핸드오프 v16·v17). HEAD = develop.
- 원격 `develop`: 로컬 `develop`·로컬 원격추적 ref·네트워크 `ls-remote` = `1814507` 3중 일치(11-23 확인). 이후 로컬 커밋이 이어짐— 미push 상태, 정확 수: `git rev-list --count origin/develop..HEAD`·`git status --short --branch`. 그 이전 원격 변동 궤적·경로는 이 문서가 알 수 없음(과거 세션 관측 기록만 존재) — 추정·반복 보고 안 함. 이 세션 push·fetch·원격 쓰기 없음.
- 원격 feature 브랜치 3개(`feature/P1-01-bootstrap`, `feature/P1-CONTRACT-01`, `feature/P1-CONTRACT-02`)는 이번 작업에서 삭제 완료(존재·main 포함 관계 선확인 후). `docs/DOC-001-baseline`은 원격 ref 없음(로컬만 존재→삭제).
- 로컬 삭제 브랜치 tip(e46e01d, 6f506b2, b43cbb9, 563e1e6) 모두 main 조상임을 `merge-base --is-ancestor`로 확인 → 커밋/파일 내용 main에 보존. develop의 main(d205bbd) 대비 진전: 문서·P1-DB 시리즈·핸드오프 커밋(상세 §D·§L).
- 커밋(최신 `9d065dc`) 기준 작업트리: 추적 파일 변경·삭제 없음(11-22 재확인; 본 티켓 변경 = 로컬 커밋 `b325b30`·`9d065dc`). 커밋 전 재확인 시점에서 로컬 `develop` = 로컬 원격추적 ref = 네트워크 `ls-remote` = `d2ddd24` 3중 일치였고, 11-21 기재 `cabc15a`와 불일치·반영 경로 미확인(사용자 확인 권장, 임의 정리 금지). 현재 로컬 `develop` = `9d065dc` — 원격 `d2ddd24` 기준 **ahead 3**(11-22 보고 시점: `b325b30`·`9d065dc`·`d39aa84`)·미push(승인 필요). 미추적 파일(변경·삭제·추적 금지): `Docs/draft.md`(이전 세션 발견, 보호 대상·미수정). `ses1`(1,434,427B, 2026-11-14 12:47) — 사용자 확인: 세션 대화 백업(민감정보 포함 가능) → 원문 비출력 원칙, 삭제·이동·추적 금지(별도 승인 전).
- 참고: 최종 main 갱신·브랜치 정리 이후 로컬 상태 기준. 그 사이 외부 변경 여부는 보장 불가 → 다음 세션에서 재확인.
- 2026-11-28 재확인: 로컬 `develop` = 로컬 추적 ref `origin/develop`=`b28e576` 기준 **ahead 3 이상**; 네트워크 원격 값은 이 세션 미조회(`미확인`) — 상위 bullet들의 11-22/11-23 네트워크 관측값은 당시 기록이며 현재와 다를 수 있음. 이 세션 fetch·push·원격 쓰기 없음; 원격 대비 로컬 선행 여부는 `git status --short --branch`·`git rev-list --count origin/develop..HEAD`로 재확인, 정확 수·원격 값은 시점 의존(문서 작성 이후 로컬 커밋 가능).

## D. 완료 작업(커밋/파일로 검증된 범위)

- DOC-001 문서 기준선: b03027f, e46e01d.
- P1-01 bootstrap(162376f) + 테스트 보완(6f506b2): 스캐폴딩, 계약, 테스트, CI.
- CONTRACT-01 b43cbb9(공유 envelope 계약 강화), CONTRACT-02 563e1e6(엄격 version·unknown-field 정책) → ENGINE_SPEC §12.1에 반영.
- P1-DB-HARDEN-01 ①·② 로컬 구현·기본 검증(2026-11-17, 커밋 6121953): ①왕복 테스트를 기본 실행 경로에서 분리(명시적 opt-in 게이트)하고, 파싱된 URL 성분(dialect·loopback host·port·비보호 DB명 — 이름만으로 판정 금지) 검증 통과 시에만 UUID 스크래치 DB에서 업그레이드/다운그레이드/재적용 + 생성·정리(강제 드롭·잔존 확인·실패 시 보장)·부정 가드 단위 테스트 ②DB 오류 경계 테스트(연결 실패 503 정적 본문·자격증명/접속정보 비노출·롤백·커넥션 반환, 비연결 SQLAlchemyError 500 비-503) — 기본 실행 DB-free 유지. 상세 §G·§K.
- P1-DB-HARDEN-01 2차 리뷰(사용자 지시, 2026-11-17) 수정: ① skip 조건을 즉시 평가되는 bool로 변경 — opt-in 시 반드시 실행(기존 lambda는 pytest가 callable을 bool() 처리해 상시 skip이었음), 비활성화 시 정상 skip, 잘못된 값은 명시적 수집 실패; 실행·스크래치 대상 검증 강화 ② `get_db`가 연결 장애급 SQLAlchemy/psycopg 예외를 DatabaseUnavailableError로 정규화 — 제약 위반·쿼리 오류 비-503, rollback·세션 종료 유지, 접속정보 비노출; 무-DB 실제 요청 503 테스트·분류기 단위 테스트 추가. 커밋 8edd333·c3fd0e6; 기본 스위트 108 passed/8 skipped·Ruff 통과; 라이브 전건·격리 실제 실행은 환경 보류(§G·§K).
- P1-DB-HARDEN-01 ③ 로컬 처리(2026-11-17): `docker/compose.yaml` db healthcheck 추가(`docker compose config` 파싱 확인 — 런타임 health 미검증; 커밋 6c83a71), `Docs/LOCAL_DEV.md` DB 검증 티어·로컬 DB 현황 갱신(커밋 b216e8d), sessionmaker 검토 기록, `001` 처리 방침 문서 제안(제품 결정 필요). 상세 §G·§K.
- P1-DB-HARDEN-02(2차 안정화, 2026-11-18, 커밋 77140e0·4dcf7ae): 격리 검증을 클래스 레벨 skipif 영향 밖(모듈 레벨)으로 이동 — 옵트인 시 전제 미충족(URL 없음)이 skip이 아닌 실패로 드러남; 오류 분류를 cause 기반(클래스명 단독 판정 금지)으로 정밀화 + rollback 실패 시 원 오류·분류 보존(정적 로그); 분류기 단위·롤백 실패·무-DB 실제 요청 503·옵트인 규칙 테스트 추가. 기본(DB-free) 실행 유지.
- 핸드오프 문서 갱신 v8·v9·v10·v11·v12·v13 (2026-11-17~19; 문서 커밋 2e87668·284150f·1a438e5·59fe67b·b1e2db0·2ed9b31·50738e3·9cdd1bd; 9cdd1bd = v13 초안 문서 반영). 코드 커밋 77140e0·4dcf7ae(2차 안정화)는 별도.
- PR #1(fedd3dd), #2·#3(d205bbd) 병합으로 origin/main=d205bbd. (원격 CI 성공은 이전 세션 보고 사실 — 로컬에서 재실행/확인 불가, 미검증.)
- GIT-REORG-01/세션 복구: fetch, `main` eeacba3→d205bbd fast-forward(발산·충돌 없음), `develop` 생성(d205bbd), 로컬 4개 브랜치 안전 삭제(일반 삭제), 원격 3개 feature 브랜치 삭제(승인 범위), AGENTS.md 개정 + 본 HANDOFF 생성. 후속 develop에 문서 커밋 4a38fe4.
- P1-DB-01B 개발 DB 구축(2026-11-15, 로컬·승인 범위): Docker Engine 연결 정상 확인 후 `postgis/postgis:17-3.7` pull, Compose로 컨테이너 `4ddalla-db` 기동(`127.0.0.1:5432` 바인딩), PostgreSQL 17.12 접속, PostGIS 3.7 활성화 확인, 테스트 행 재시작 후 보존 검증(1→1), 테스트 표 삭제. 로컬 전용 `docker/.env` 생성(값 비기록·Git 제외 확인). 상세 §G.
- P1-DB-02 앱–DB 연결·마이그레이션 기반(2026-11-16, 로컬·승인 범위): `app/db` 패키지(config·engine·errors·base·dependencies), `app/main.py` 핸들러 등록, 의존성 핀(Alembic==1.20.1·SQLAlchemy==2.0.57·psycopg[binary]==3.3.9 — 로컬 `.venv` 설치), `alembic.ini`+`alembic/env.py`+최초 마이그레이션(검증용 임시 표 `p1db02_migration_probe`, 도메인 테이블 없음), 통합 테스트 `tests/test_db_layer.py`. 로컬 커밋 5fac38e.
- P1-DB-02B 라이브 검증·마무리(2026-11-16, 로컬·승인 범위): 엔진 접속 확인, 정지돼 있던 컨테이너 `4ddalla-db` 기동(볼륨 무변경), `tests/test_db_layer.py` 라이브 4건 포함 15 passed, Alembic 온라인 왕복(base→001→downgrade→재적용; 최종 001 적용 — 검증 표만 추가, 기존 데이터·확장 표 보존), `alembic.ini` path_separator 보강(1a7af5a). 상세 §G·§K.

## E. 미완료 작업

- 원격 `develop` push: 미실행(승인 범위 밖). 11-22 재확인: 로컬 `develop` = `origin/develop`(추적) = 원격(네트워크 `ls-remote`) `d2ddd24` 3중 일치 — 11-21 기재(`cabc15a`)와 불일치, 반영 경로·시점 미확인(§C·§I; 사용자 확인 권장). 이 세션 push·fetch·원격 쓰기 없음. 11-22 이후 로컬 커밋 3건(`b325b30`·`9d065dc`·`d39aa84`) — `origin/develop`(`d2ddd24`) 기준 ahead 3(11-22 보고 시점), 미push(승인 필요).
- main 병합/배포/릴리스: 미실행(사용자 승인 필요).
- P1-DB-01/01B 개발 DB 환경 구성: 로컬 완료 — PostgreSQL 17.12 + PostGIS 3.7, Compose 로컬 실행, 명명 볼륨 영속(재시작 후 데이터 유지 확인), 개발 전용 `docker/.env`(값 비기록·Git 제외). 운영 환경 배포·서비스 스키마 구현 아님.
- P1-DB-02B 라이브 검증: 완료(2026-11-16) — 컨테이너 기동 후 pytest DB 4건 포함 15 passed, Alembic 온라인 왕복 검증. 참고: 재검증이 필요하면 §J 절차(엔진 미가동 시 사용자 기동 필요·설치/재설치 금지).
- P1-DB-HARDEN-01/02: 2차 리뷰 수정 + 2차 안정화 항목 로컬 커밋 완료(6121953·8edd333·c3fd0e6·2e87668·6c83a71·b216e8d·77140e0·4dcf7ae, 문서 커밋 별도; 2026-11-17~19; 상세 §K·§L). 라이브: 11-17~18 Engine 미도달로 보류 → 11-19 Engine 접속 회복·부분 재검증(§G: 라이브 전 그룹 통과·스냅샷·불변 확인; 격리 실측은 당시 가드가 앵커를 거부해 미실행). 잔여: 컨테이너 health 런타임·비정상 엔드포인트 실측(사용자 결정·환경 확인 필요); 격리 왕복 문제는 2026-11-21 정책 수정으로 해소(실실행 대기 — 11-22 Engine 가용→npipe 부재 1회 확인, 재시도 안 함; §M.3·§N).
- Windows 기능(WSL/가상화 관련) 상태 진단 자체는 미확인 — 기능 쿼리 실패, 권한 상승·우회 시도 안 함. 단 Docker Desktop 구동·Engine 연결은 2026-11-15 확인 정상이었고, 2026-11-18 재시도(3회) 결과는 §E·§G 참조.
- 원격 CI 상태: 로컬에서 확인 불가(미검증).

## F. 최근 변경 파일

- GIT-REORG-01: `AGENTS.md`(Git 운영 정책·핸드오프 규칙 개정), `Docs/HANDOFF.md`(신규) — develop 커밋 4a38fe4.
- P1-DB-01/01B: 진단(읽기 전용) 후 로컬 DB 구축. 로컬 전용 `docker/.env` 신규 생성 — 값 비기록·`.gitignore` 제외 확인, 커밋 대상 아님. `docker/.env.example` 무변경. `docker/compose.yaml`은 2026-11-17 db healthcheck 1건 추가(6c83a71) — 기존 구성 대비 최소 추가. 본 HANDOFF 갱신은 로컬 커밋.
- 이전 병합(d205bbd)에서 4DDALLA_AGENTS.md·4DDALLA_PROJECT_BRIEF.md 삭제 — 커밋 이력으로 보존.
- P1-DB-02: `app/db/` 신규 패키지(7파일), `app/main.py` 수정, `alembic.ini`·`alembic/` 신규(env.py·script.py.mako·versions/001_p1db02_migration_probe.py), `tests/test_db_layer.py` 신규, `requirements.txt` 핀 3종 추가.
- P1-DB-02B: `alembic.ini` path_separator 보강(DeprecationWarning 제거, 1a7af5a).
- P1-DB-HARDEN-01 2차 리뷰(사용자 지시, 2026-11-17) 수정: ① skip 조건을 즉시 평가되는 bool로 변경 — opt-in 시 반드시 실행(기존 lambda는 pytest가 callable을 bool() 처리해 상시 skip이었음), 비활성화 시 정상 skip, 잘못된 값은 명시적 수집 실패; 실행·스크래치 대상 검증 강화 ② `get_db`가 연결 장애급 SQLAlchemy/psycopg 예외를 DatabaseUnavailableError로 정규화 — 제약 위반·쿼리 오류 비-503, rollback·세션 종료 유지, 접속정보 비노출; 무-DB 실제 요청 503 테스트·분류기 단위 테스트 추가. 커밋 8edd333·c3fd0e6; 기본 스위트 108 passed/8 skipped·Ruff 통과; 라이브 전건·격리 실제 실행은 환경 보류(§G·§K).
- P1-DB-HARDEN-02(2차 안정화, 2026-11-18): 격리 검증을 클래스 레벨 skipif 영향 밖(모듈 레벨)으로 이동 — 옵트인 시 전제 미충족(URL 없음)이 skip이 아닌 실패로 드러남; 오류 분류를 cause 기반(클래스명 단독 판정 금지)으로 정밀화 + rollback 실패 시 원 오류·분류 보존(정적 로그); 분류기 단위·롤백 실패·무-DB 실제 요청 503·옵트인 규칙 테스트 추가 — 커밋 77140e0·4dcf7ae, 기본(DB-free) 실행 유지.
- P1-DATA-01 설계 준비(2026-11-19): `Docs/P1-DATA-01-physical-draft.md` 신규 — brands·stores·store_aliases·sources·source_links·source_evidence 물리 모델 초안, 사실/제안/미확정 구분, 정식 ORM·DDL·Alembic 002 미작성(DATA_MODEL v1.0.0·ENGINE_SPEC v1.0.0 근거, §8 확정 항목 잔여 목록화).
- `frontend/dist/`는 build 산출물(gitignore). 미추적 `Docs/draft.md`·`ses1`은 변경 없음.

## G. 테스트(2026-11-15 실행, 로컬)

- Ruff: `.venv\Scripts\ruff.exe check .` → All checks passed.
- Pytest: `.venv\Scripts\python.exe -m pytest -q` → 70 passed, 1 warning(StarletteDeprecationWarning: httpx/starlette TestClient — 비실패). 실패·스킵 없음.
- 프론트: `npm ci`(44 packages, 감사 0 vulnerabilities) → `npm run test` Vitest 1 file/1 test passed → `npm run build` Vite 8.3.8 성공, `dist/` 생성(gitignore).
- Docker/DB(2026-11-15, 로컬): Docker Desktop 최초 실행·초기 설정(사용자) 후 Engine 연결 정상 — `docker info` ServerVersion **29.9.3**. `docker compose -f docker/compose.yaml up -d db` 정상: 네트워크·볼륨(`docker_db-data`) 생성, 컨테이너 `4ddalla-db` Up, **`127.0.0.1:5432` 바인딩(루프백 전용)**, 기동 로그 "database system is ready to accept connections".
- 접속: `docker exec 4ddalla-db psql -U 4ddalla -d 4ddalla` 성공 — **PostgreSQL 17.12 (Debian 17.12-1.pgdg13+1)**.
- PostGIS: 확장 활성화 확인 — **PostGIS 3.7 USE_GEOS=1 USE_PROJ=1 USE_STATS=1**(`PostGIS_Version()`).
- 영속성: 테스트 표 `persistence_probe` 1행 삽입 → `docker compose restart db`(볼륨 유지, `down -v` 아님) → 재시작 후 1건 확인 → 테스트 표 삭제. 볼륨 `docker_db-data`(driver local) 잔존 — 의도된 영속 데이터 볼륨.
- 이미지: `postgis/postgis:17-3.7` pull 성공(태그 실재 확인).
- 2026-11-16 P1-DB-02: Ruff `check .` → All checks passed. Pytest(DATABASE_URL 미설정): 81 passed, 4 skipped(DB 그룹 skip — 설계대로), 경고 1(기존 StarletteDeprecationWarning, 비실패). Alembic 오프라인 경로(`upgrade head --sql`): ini 파싱·스크립트 발견·SQL 방출 정상, 자격증명 미출력. 라이브 DB 그룹 4건·online 마이그레이션: 엔진 정지로 미실행. 참고: `alembic.ini` 비-ASCII 문자가 configparser(cp949 locale) 파싱을 깨뜨려 ASCII로 수정. 커밋 시 LF→CRLF 정규화 경고 확인(core.autocrlf=true 동작; 저장소는 LF 정규화).
- 주의(검증 한계): 실제 `.env` 작성 후 `docker compose config` 재실행 안 함(값 출력 가능 — 회피; 기동 성공이 변수 해석의 실제 증명). 전체 `docker inspect`·컨테이너 env 덤프 회피(비밀 노출 방지). 호스트 PATH에 `psql`·네이티브 PostgreSQL 없음(서버는 컨테이너 내; 비전형 설치 경로 배제 못 함 — 미설치 단정 아님). 부트스트랩 스위트는 DB-free이며, DB 통합 테스트는 이후 추가되어 별도 운영.
- 2026-11-16 P1-DB-02B(라이브 검증): Docker Engine 접속 정상(29.9.3), `4ddalla-db` 정지(Exited 255) → `docker start` 기동, psql 정상·포트 `127.0.0.1:5432` 유지. 사전 상태(4ddalla DB): 사용자/도메인 테이블·데이터 없음, PostGIS/토폴로지 확장 부트스트랩 표만, alembic_version·프로브 없음. pytest(로컬 `docker/.env` 유래 DATABASE_URL 주입, 값 비기록): `tests/test_db_layer.py -v` → **15 passed**(라이브 4건: 접속 성공·commit/rollback·커넥션 반환·Alembic 경유 upgrade/downgrade). Alembic 온라인: `current`(base) → `upgrade head`(001) → 표·버전 확인 → `downgrade base`(프로브 제거; `alembic_version` 표는 0행 잔존 — Alembic 동작) → `upgrade head` 재적용 확인 → 최종 revision 001 적용(되돌리기 가능·검증 표만 추가, 기존 데이터/확장 표 보존, 잔여 테스트 표 없음). 발견: (a) `alembic.ini` path_separator DeprecationWarning → 보강(1a7af5a); (b) psycopg/SQLAlchemy 원본 예외는 접속정보(conninfo) 표시 가능(관측) — 자체 계층은 정규화·억제. 보안: URL/값 미출력, `docker/.env` 무시·비추적 유지, 다른 컨테이너·볼륨 무변경. 프론트엔드: 변경 없음 → 미재실행(2026-11-15 기록 참고).
- 2026-11-17 P1-DB-HARDEN-01 ①·② 기본 검증(로컬·DB-free): Ruff 0.17.4 `.venv\Scripts\ruff.exe check .` → All checks passed(미커밋 변경분 I001 1건 자동 정렬·B008 3건은 `# noqa: B008`+docstring으로 FastAPI DI 의도 명시). Pytest `.venv\Scripts\python.exe -m pytest -q -ra -p no:cacheprovider` → **92 passed, 8 skipped**(DATABASE_URL 미설정 — DB 그룹 6건 skip은 설계상, 격리 opt-in 미활성 2건), 경고 1(기존 StarletteDeprecation — 비실패), **실패 0**. DATABASE_URL은 프로세스/사용자/머신 환경 모두 미설정 확인. 라이브 DB·Alembic 온라인 재검증 미실행 — 미검증 유지. `git diff --check` 공백 오류 없음(LF↔CRLF 변환 안내만). 변경 규모 +341/−25.
- 2026-11-17 2차 리뷰 수정 검증(로컬·DB-free): Ruff 0.17.4 `.venv\Scripts\ruff.exe check .` → All checks passed. Pytest `.venv\Scripts\python.exe -m pytest -q -ra -p no:cacheprovider` → **108 passed, 8 skipped**(DATABASE_URL 미설정 — DB 그룹 6건 skip은 설계상, 격리 opt-in 미활성 2건), 경고 1(기존 StarletteDeprecation — 비실패), 실패 0. 신규분 +16: skip 조건 의미론 8(파라미터 7·오류 1)·분류기 7·무-DB 실제 요청 503 1. 근본원인 진단: pytest 9.2.0은 skipif 비문자 조건을 bool() 평가(_pytest/skipping.py:139) — 기존 lambda는 상시 skip이었고 잘못된 env 값도 무시됐음(임시 재현 진단 후 파일 삭제; 수정 전 tree는 커밋 diff로 검증).
- 2026-11-17 2차 리뷰 라이브 검증 시도: Docker Engine 접속 시도 — 현재 컨텍스트(`desktop-linux`, npipe dockerDesktopLinuxEngine) 엔드포인트 부재로 실패. 설치·재설치·컨텍스트 우회 없음(핸드오프 규칙) → 라이브 전건·격리 실제 실행·컨테이너 health 상태 확인 보류. 컨테이너·볼륨·DB 무접촉(연결 시도 없음), 미검증. → 11-19 Engine 재접속 성공(29.9.3), 이후 진행은 신규 항목.
- 2026-11-18 검증 시도 추가(비-DB·라이브 시도): 비-DB 회귀 — Ruff 0.17.4 `All checks passed`; pytest 108 passed/8 skipped(설계상 skip: DB 미설정 6·opt-in 미활성 2), 경고 1 비실패·실패 0. 라이브 — Docker Engine 접속 3회 재시도(20초 간격, 현재 컨텍스트 엔드포인트 부재) 모두 실패: 설치·재설치·컨텍스트 우회 없음(핸드오프 §J 규칙) → 라이브 전건·격리 실제 실행·스크래치 생성/왕복/삭제 독립 확인·베이스라인/사후 일반 DB 비교·컨테이너 상태/health 런타임 **미실행·보류**(사용자 기동 필요). 컨테이너·볼륨·DB 무접촉(연결 시도 없음), 미검증.
- 2026-11-18 P1-DB-HARDEN-02 비-DB 검증·강제 실행 확인: Ruff 0.17.4 `All checks passed`; `pytest -q` 114 passed/8 skipped(설계상 skip: DB 미설정 6·opt-in 미활성 2), 실패 0. 옵트인+URL 미설정 강제 실행 → 격리 2건 **failed**(44 passed/6 skipped, 파일 단위) — 전제 미충족이 skip 아님; 옵트인+도달 불가 URL → 7 failed/45 passed/0 skipped — 연결 실패 은폐 없음(단 5432 접속이 거부가 아닌 타임아웃으로 실패해 대상 소유 확인 불가 → 생성·왕복 등 파괴적 단계 중단·대상/권한 확인 후 재개).
- 2026-11-17 (③ 마무리): `docker compose -f docker/compose.yaml config --no-interpolate --no-env-resolution` → 구조 파싱 정상·healthcheck 인식, `$$` 리터럴 유지·값 비출력; 컨테이너 기동·health 상태 관찰 없음(당시 미검증). 마크다운/compose 변경분 — ruff·pytest 대상 아님.
- 2026-11-19 라이브 검증(Engine 접속 회복, 사용자 기동 후):
  · 접속·기동: `docker info` ServerVersion 29.9.3 정상; `docker start 4ddalla-db` → running(기존 볼륨 유지). Compose 정의 `healthcheck`[6c83a71]는 **실행 컨테이너에 반영돼 있지 않음**(런타임 health 객체 부재 — 재생성류 필요, 시나리오·시점 사용자 결정; 이번에 변경하지 않음).
  · 사전(읽기 전용) 스냅샷: DB `4ddalla` · PostgreSQL 17.12 · alembic revision **001** · 테이블 `alembic_version, layer, p1db02_migration_probe, spatial_ref_sys, topology` · 격리 scratch iso **없음** · 역할 superuser/CREATEDB(플래그만 확인·부여 없음).
  · 라이브 테스트: `pytest tests/test_db_layer.py -v`(URL 주입, 값 비출력) → **50 passed, 2 skipped**(2 = opt-in 미활성 격리·설계상 skip; warning 1 비실패) — 라이브 전건 수행.
  · 전체 스위트(URL 주입) → **120 passed, 2 skipped**.
  · 격리 강제 실행: (11-18 기록) 옵트인+URL 미설정 → 격리 2건 **failed**(44 passed/6 skipped, 파일 단위) — 전제 미충족은 skip 아님; 옵트인+도달불가 URL(5432 타임아웃) → **7 failed / 45 passed / 0 skipped** — 연결 실패 은폐 없음. (11-19 실기) 옵트인+URL 설정(개발 DB 대상) → 당시 가드가 앵커를 거부해 2건 failed·왕복 미실행 — 실제 대상(스크래치)과 접속 기준(앵커) 혼동으로 판정된 정책 오설계(2026-11-21 가드 정책 수정 — §M.3).
     - ⚠ 11-19 실기 당시 설정 URL의 대상 DB가 개발용 `4ddalla`였고 가드(당시 정책)가 앵커를 거부해 **2건 failed·왕복 미실행** — 안전 실패 표면화였으나 원인은 정책 오설계 — 11-21 가드 정책 수정: `4ddalla` 등 앵커 허용 + 대상 스코프(생성·업그레이드·다운그레이드·삭제)=스크래치 UUID 강제 검증 + 서버·권한 사전 식별 + 불확실 시 미시작 (§M.3; 재실행은 엔진 도달 시).
  · 사후(읽기 전용) 스냅샷 = 사전과 동일(revision 001, 테이블 동일 집합, 스크래치 잔존 없음; 테스트 임시 표는 신규 테스트가 생성 후 정리) → **데이터·revision 불변 확인**.
  · 런타임 health 객체 없음(compose 정의 `healthcheck`≠실행 컨테이너) — 반영엔 재생성류 필요, 사용자 결정 사항, 이번에 변경하지 않음. 임시 스크립트(세션분) 정리 완료; 이전 관찰 미출처 3건 §I 유지.
- 2026-11-21(본 티켓): 격리 가드 **정책 수정** — 앵커는 로컬 개발 루프백 DB 허용(`4ddalla` 등), 생성·업그레이드·다운그레이드·삭제 스코프=UUID 스크래치 강제 검증, 서버 식별·피어·CREATE 권한 사전 점검, 불확실 시 미시작(§M.3). 엔진 1회 확인 **미도달**(환경 차단 — 반복 재시도 안 함) → 격리 강제 실행·개발 DB 스냅샷·health 조회 **미실행**. 오프라인 DDL 방출 rc 0·구현 검사·DB-free 회귀 통과(§M.4).

## H. 개발 환경(관측값)

- Python 3.11.9; `.venv` 사용(관측: pytest 9.2.0; ruff 0.17.3 관측 후 2026-11-17 `.venv\Scripts\ruff.exe --version` = 0.17.4로 requirements 핀과 일치 — 그 사이 환경 갱신 경위는 미확인).
- Node v24.21.0, npm 11.19.0, Git config observed (name/email withheld — personal data, 핸드오프 비기록 원칙).
- Docker CLI 29.9.3 + compose 플러그인. 컨텍스트 2개: `default`(npipe docker_engine)·`desktop-linux`(진단 시점 현재 선택). 진단 단계에선 `desktop-linux` 엔진 연결이 실패했고 Desktop 실행 파일 일반 경로·서비스·파이프도 미확인이었으나, **사용자가 Docker Desktop 최초 실행·초기 설정을 완료(2026-11-15)한 뒤 Engine 연결 정상 확인**(`docker info` ServerVersion 29.9.3) — 이전 "설치/실행 미확인" 관측은 이 시점 기준으로 해소. 단, 그 이전 항목들은 당시 기준 기록으로 보존. 2026-11-18: 현재 컨텍스트 엔드포인트(npipe dockerDesktopLinuxEngine) 부재로 Engine 도달 불가 — 20초 간격 3회 재시도 동일; 설치·재설치·컨텍스트 우회 없음, 사용자 기동 필요(§G). **2026-11-19: Engine 접속 성공(29.9.3)·컨테이너 기동·라이브 검증 진행** — 그간 미도달의 계기·경로·일시 미상(단정 금지, 기록만); 잔여 미실행 항목은 필요 시 §J 6절차.
- WSL: `wsl` 명령 동작. 진단 시점 배포판 목록에 `docker-desktop` Stopped(컬럼 값 2 — 출력 인코딩 일부 깨짐, 판독 한계), `wsl --status` 세부 출력 판독 불가. 이후 WSL 배포판 상태 재측정은 안 함(DB 작업에 불필요 — Engine은 Desktop 컨텍스트로 동작).
- 가상화·하드웨어(CIM 관측값, 신뢰도 한계 명시 — 미지원 단정 금지): HypervisorPresent True, VirtualizationFirmwareEnabled True, SecondLevelAddressTranslationExtensions False, Windows 11 Pro 빌드 26300, AMD Ryzen 5 7500X3D 6코어/12스레드, 물리 메모리 ≈31GiB, 보드 Gigabyte B650M K.
- PostgreSQL: 호스트 PATH·서비스 목록에서 psql/pg_ctl/postgres/initdb 및 postgres 서비스 미발견(비전형 설치 경로 가능성 — 미설치 단정 아님; 서버는 컨테이너로 제공: PostgreSQL 17.12). winget 존재, choco/scoop 미발견.
- .env: 진단 시점 `.env`·`docker/.env` 부재였음(템플릿 `docker/.env.example`만 존재) → P1-DB-01B에서 **로컬 전용 `docker/.env` 생성**(개발 값·값 비기록·`.gitignore` 제외 확인). 템플릿 무변경. line ending: core.autocrlf=true(문서 기재 — 실측 미확인). OS Windows.

## I. 위험 및 미결정

- OPEN-001~011(장소/지도/OCR/LLM/검색/호스팅/로컬→서버 전달/점검주기/보관/알림/DDL·클래스) 미정 — 에이전트 독자 확정 금지(DECISIONS).
- 승인 범위 밖 금지: PR 생성·main 병합/푸시·배포(사용자 승인 필요), force push·강제 삭제·reset --hard·rebase·cherry-pick·이력 재작성, 승인 범위 밖 원격 쓰기·코드 수정. **`origin develop` 푸시는 승인 티켓·필수 검증 통과 시 자동 허용(AGENTS.md §4, 2026-11-29).**
- `Docs/draft.md`: 사용자 별도 지시 전 수정·삭제·추적 금지, 없어도 재생성 금지.
- `ses1`: 세션 대화 백업(사용자 확인, 1,434,427B) — 민감정보 포함 가능, 원문 비출력 원칙, 삭제·이동·추적 금지(별도 승인 전).
- Windows 시스템 수준 변경(설치·기능 활성화·재부팅·권한 상승)은 승인 범위 아님 — P1-DB-01 진단은 읽기 전용이었고, P1-DB-01B의 이미지 pull·컨테이너 기동은 본 티켓 승인 범위 내 로컬 작업. 다른 프로젝트 Docker 리소스 미변경(진단 시점 컨테이너·볼륨 전무 → 작업 후 `4ddalla-db`·`docker_db-data`만 존재).
- 원격 `develop` 변동 관찰: 관찰값 순차 9b937e8 → d385ddd → 65f30e3 → 284150f → 1a438e5 → 59fe67b(11-18) → 50738e3(11-19; 로컬 원격추적·재확인 일치) / 로컬 추가 77140e0 → 4dcf7ae → b1e2db0 → 2ed9b31 → 50738e3 → 9cdd1bd. 최신 확인: 로컬 `develop` 9cdd1bd, 원격 50738e3 — 차이 1(9cdd1bd) · 그 이전 정렬 경로·시점 미확인 → 사용자 확인 권장·임의 정리 금지(필요 시 확인).
- `%LOCALAPPDATA%\Temp\opencode` 에 출처 미확인 진단 스크립트 3건 관찰(2026-11-18): `probe2.py`(1,472B)·`probe_envelope.py`(2,342B)·`probe_iso.py`(1,868B). 이 세션 작성 여부 확인 불가 — 내용 미열람·미수정·미삭제(사용자 확인 권장).
- docker/.env·컨테이너 DB·볼륨(`docker_db-data`)은 **로컬 개발용**: 비밀번호 등 값은 어떤 문서·보고서·Git에도 기록 금지(준수 — 핸드오프·보고 비기록). 볼륨 삭제 금지(예: `down -v`·volume rm — 향후 티켓 포함). DB 포트는 `127.0.0.1` 바인딩(외부 미노출).
- 애플리케이션–DB 연결 코드는 P1-DB-02로 구현 완료(로컬 커밋 5fac38e, 로컬 전용), P1-DB-02B로 라이브 검증 완료. 참고(관측): psycopg/SQLAlchemy 원본 예외는 접속정보(conninfo)를 표시할 수 있음 — 자체 계층(check_connection·alembic env·핸들러)은 정규화·억제; 원시 예외를 그대로 로깅·출력하지 않도록 유의. 로컬 개발 값은 비커밋·비기록.
- HANDOFF와 실제 상태 불일치 가능(특히 원격·타 세션 변경) → 다음 세션에서 실제 상태 재확인.
- 원격 CI·머지 이후 외부 변경은 로컬에서 검증 불가(미검증).

## J. 다음 세션 지시(우선 순서)

1. `AGENTS.md` 읽기 → 2. 본 `Docs/HANDOFF.md` 읽기 → 3. 해당 명세 읽기 → 4. 실제 상태 재확인: `git status --short`, `git branch -avv`, `git log --oneline -5`, `git rev-parse develop main origin/main`, `git ls-remote --heads origin` — HANDOFF와 다르면 실제 상태 기준 갱신·차이 보고(원격 develop 변동 주체·시점 미확인 — 필요 시 사용자 확인) → 5. 다음 작업은 **현재 사용자 승인 티켓 지시 우선** — P1-DB-HARDEN-01·02 로컬 작업 완료(커밋 2026-11-17~19, 11-19 라이브 부분 재검증 §G); 잔여: 격리 스크래치 왕복·개발 DB 사전점검·002 적용 판단(§N — Engine 가용 시 §6 1→8 순서; 미만료 시 사용자 결정)·컨테이너 health 런타임(사용자 결정·환경 확인); 승인 대기: 원격 `develop` push(11-22 기준 로컬=원격 3중 일치 `d2ddd24`, 11-21 기재 `cabc15a`와 불일치 — §C)·main 병합·배포(§E). → 6. 라이브 DB 확인(절차 분리): 개발 DB(`4ddalla`)는 **읽기 전용 점검만** — `alembic current`·revision/표 확인, 마이그레이션 적용 전 사전 점검(프로브 표 데이터 유무·예상 스키마 대조; 이탈 시 적용 중단). 마이그레이션 적용은 변경 티켓의 승인 범위에서 `upgrade head`로 수행(**개발 DB에서 `downgrade base` 실행 금지** — 스키마 복원 목적 다운그레이드는 일반 운영 절차가 아니며, 복원이 필요하면 별도 복구·백업 정책을 따른다). 파괴적 왕복(upgrade→downgrade→재적용, 스크래치 생성·삭제)은 **로컬 Docker PostgreSQL 서버의 UUID 스크래치 DB에서만**: `tests/test_db_layer.py`의 격리 검증(옵트인 `DDALLA_TEST_ISOLATED_MIGRATION_DB=1`)이 앵커·서버·권한·스코프를 사전 식별하고 생성·왕복·정리·잔존 여부를 확인하며, 식별이 불확실하면 시작하지 않는다. (구버전 가이드의 '개발 DB 대상 왕복' 서술은 폐기 — 역사 기록(§G 11-19 항목 등)에만 남김.) 이후 작업은 `Docs/LONG-RUN-01.md` 트래커 기준(PART C 서현역 POC 선행 조건·실행, PART E SourceDiscovery) — 현재 사용자 승인 티켓 지시 우선.

## K. P1-DB-HARDEN-01 — ①·②·③ + 2차 리뷰 수정 + 2차 안정화 항목 완료 / 라이브 부분 재검증(2026-11-19)·잔여 보류(핸드오프 v14, 2026-11-17~20)

지시 접수(2026-11-16): P1-DATA-01 전 코드 리뷰 후속. ①(P0) 마이그레이션 왕복 테스트 격리 ②(P1) 실제 FastAPI 엔드포인트 오류 처리·구분·비노출 ③ 운영 안정성(컴포즈 healthcheck·테스트 명령 분리·sessionmaker 검토·001 후속 제거 문서화) ④검증. 도메인 테이블 신규 생성 없음. develop 작업·로컬 커밋·핸드오프 갱신·보호 파일(ses1·Docs/draft.md) 준수·push/PR/병합/deploy 금지.

상태: ①·②·③ 로컬 처리 완료 + 2차 리뷰 수정 2건 + 2차 안정화 항목 로컬 처리 완료(2026-11-17~18; 커밋 6121953·2e87668·6c83a71·b216e8d·8edd333·c3fd0e6·77140e0·4dcf7ae — §D·§G). 세부: ③ 중 healthcheck는 설정 파싱까지 확인(런타임 health 미검증), 문서화·검토 기록 완료, `001`은 방침 문서 제안까지. 2차 리뷰(사용자 지시) ①·② 및 안정화 항목(격리 필수 실행 보장·분류 정밀화·rollback 견고성) 로컬 구현·기본 검증 완료(아래). 도메인 테이블 신규 생성 없음 · 원격 작업 없음. 라이브·격리 실제·스크래치 독립 확인·베이스라인 비교·health: Engine 미도달(11-18)로 보류 → 11-19 접속 회복 후 라이브 전 그룹 통과·사전/사후 스냅샷 동일·scratch 없음 확인; 격리 왕복은 가드 차단(보호 범용 DB 대상)으로 미실행; 컨테이너 런타임 health 객체는 부재(재생성류 필요 — 사용자 결정); 비정상/도달불가 엔드포인트 실측은 설계상 대상 아님.

2차 안정화 항목 처리(2026-11-18, 커밋 77140e0·4dcf7ae; 로컬·기본 실행 검증):
- 격리 검증을 모듈 레벨로 이동해 클래스 레벨 `skipif` 간섭 제거 — 옵트인 시 전제 미충족(URL 없음)·연결 실패가 **skip이 아닌 실패**로 표면화(기본 실행 114 passed/8 skipped, 실패 0; 강제 실행에서 격리 2건 failed — §G).
- 분류기 cause 기반 정밀화(드라이버 원인·engine/pool 가용성만 연결 클래스; 클래스명 단독 판정 금지 — 리뷰 요구) + rollback 실패 시 원 오류·분류 보존(정적 debug 로그; 세션 close는 유지).
- 테스트: 분류기 단위·rollback 실패 2종·무-DB 실제 요청 503·옵트인 규칙 — §G의 강제 실행 결과 참조.

읽기 전용 분석 기록(분석 시점 사실; 해소 항목 표시):
- (분석 시점 구조 → ①로 해소) `TestLiveDatabase`가 클래스 레벨 `skipif(not DATABASE_URL)`; 왕복 테스트가 `get_database_url()` 대상에 `command.upgrade/downgrade`를 실행 — DATABASE_URL이 일반 개발 DB를 가리키면 그 DB에 `downgrade base`가 실행될 수 있는 구조였음(이번 P0의 직접 대상).
- (③ 검토 기록) `app/db/dependencies.py`: `get_db`가 요청마다 `sessionmaker` 생성(Engine은 캐시) — 검토 메모: 변경 불요(Engine 지연·캐시 바인딩, 세션은 사용 시에만 연결, 생성 비용 미미; 모듈 상수화는 지연 초기화·무환경 import 제약과 충돌). 채택 여부는 리뷰어 확인 가능.
- (2차 안정화) 분류기 cause 기반 정밀화(그룹별 원인 직접 인상/래핑 `orig`; 클래스명 단독 판정 금지) 및 rollback 실패 보존(리뷰 지적분, 2026-11-17 구현).← 2차 안정화 즉시 반영(77140e0).
- (②에서 해소) 분석 시점 `app/main.py` 라우트는 `/health`뿐 — 시험 방식은 **테스트 내 소형 probe 앱**(기존 핸들러·`get_db` 재사용)으로 결정·구현(배포 라우트 추가 없음) — 기록.
- (③ 처리) `docker/compose.yaml`: db 서비스 healthcheck 없음 → 추가·파싱 확인(`pg_isready`, 변수 `$$` 이스케이프·최소 파라미터; 런타임 health 미검증). 자격값은 `docker/.env` 유래·비기록 유지.
- Alembic 이력: `001` 단일 root(검증용 프로브 표). P1-DB-02B 중 로컬 dev DB에 001 적용됐던 상태(데이터·볼륨 무변경; 검증 표 잔존) → ③ 잔여: 처리 방침 문서 제안(서비스 마이그레이션 추가 후 별도 후속 마이그레이션으로 드롭) — 제품 결정 필요, 임의 삭제·이력 재작성 금지.
- DB 역할 `4ddalla`: superuser·CREATEDB 보유(서버 내 스크래치 DB 생성 가능 — 격리 실행 경로 후보; 최소권한 정비는 후속 과제).
- 도구 확인: SQLAlchemy `URL.render_as_string(hide_password=True)` 존재('***' 마스킹; `False`면 평문 노출 — 출력 금지 원칙 유지). `docker compose config`에 `--no-interpolate`·`--no-env-resolution` 있음(변수 비추출 검증 후보; 이번엔 --help 확인만).
- 로컬 헬퍼(비커밋·세션 로컬): `%LOCALAPPDATA%\Temp\opencode\run_with_db_env.py` — docker/.env(POSTGRES_USER/PASSWORD/DB)로 URL 조립·주입, 값 비출력.

구현·검증 결과(2026-11-17~18, 로컬·기본 실행 기준)와 ③ 잔여·2차 리뷰·2차 안정화 결과:
- ①(완료): 왕복 테스트 기본 경로 제외·명시적 opt-in(`DDALLA_TEST_ISOLATED_MIGRATION_DB`=1/true/yes/on); 대상 검증은 파싱된 URL 성분 — dialect `postgresql+psycopg`·loopback `127.0.0.1`/`::1`·포트 5432·비보호 DB명(이름만으로 판정 금지 유지); 스크래치명 UUID 생성(설정에서 가져오지 않음); 유지 엔진으로 스크래치 생성→`upgrade head`→`downgrade base`→재적용→강제 드롭(`WITH (FORCE)`)+잔존 확인, 실패 시에도 정리; 부정 가드 단위 테스트(미활성/보호 DB/비루프백·타 포트/타 dialect/미해석 URL).
- ②(완료): 연결 계열 오류→503 정적 본문(비노출·롤백/커넥션 반환 확인), 비연결 SQLAlchemyError→500 계열(비-503; 합성 시험+라이브 그룹 설계); 자격증명·접속정보 응답/로그 비노출. 시험 방식은 테스트 내 probe 앱 채택(배포 라우트 추가 없음).
- ③(완료·문서화/검증 경계): docker/compose db healthcheck(`pg_isready`·`$$` 이스케이프; 설정 파싱 확인, 런타임·라이브 DB 재검증 미실행) + 테스트 명령 3단 문서화 — 기본 DB-free / DB 검증 명시 명령 / 격리 opt-in(CI 무변경, LOCAL_DEV) + sessionmaker 검토 기록(의견: 변경 불요 — 위 사유) + `001` 처리 방침 문서 제안 — 제품 결정 필요.
- 2차 리뷰 ①(완료·기본 검증): skip 조건을 즉시 평가되는 bool로 변경 — pytest가 callable 조건을 bool() 평가해 기존 lambda는 상시 skip·잘못된 env 값 무시였음(소스 확인+재현 진단, 임시파일 삭제). opt-in 시 실행 조건(False)·비활성 정상 skip·잘못된 값은 수집 단계 명시 실패. 클래스 밖(모듈 레벨) 배치로 클래스 레벨 skipif 간섭 제거, 실행·대상 검증: 격리 왕복이 in-force DATABASE_URL·인스펙터 대상이 스크래치임을 단언, 드롭 후 잔존 0 확인 로직 유지 — 라이브 실행은 재판정 대상(보류).
- 2차 리뷰 ②(완료·기본 검증): 분류기 — 드라이버 원인 기반(OperationalError류·Disconnection/Timeout·psycopg 연결/인터페이스 클래스, wrapped `orig` 포함) 수용, 무-운전 원인 `OperationalError`·IntegrityError/ProgrammingError/일반 오류 거부; rollback 실패 시 원 오류·분류 보존(정적 로그); 아무 DB 없는 실제 요청에서 도달 불가 엔드포인트→503 정적 본문·응답/로그 무유출·풀 반환. 라이브 연결 실패·제약 위반 확인은 전건 실행 시(보류).
- ③ 잔여·보류(11-19 진행분 제외): 격리 마이그레이션 실제 실행 — 가드가 보호 범용 DB 대상 실행을 차단해 미실행(대상 소유·설정 확인 필요; 생성/업그레이드/다운그레이드/삭제·권한 부여 안 함, 기존 불변); 컨테이너 런타임 health 객체 — compose 정의≠실행 컨테이너, 반영엔 재생성류 필요(사용자 결정, 이번에 변경 안 함); 비정상/도달불가 엔드포인트 라이브 실측은 설계상 대상 아님. 컨테이너·볼륨·개발 DB 데이터는 불변.
- 제약: 로컬 개발 DB만(운영·타 프로젝트 금지), 볼륨·기존 데이터·이력 보호, `docker/.env` 값 비기록, 보호 파일 불변.
- 2026-11-19 라이브 재검증(Engine 접속 회복 후, 사용자 기동): 접속 정상(29.9.3), `docker start 4ddalla-db` → running(기존 볼륨 유지). 사전 스냅샷(읽기 전용): DB `4ddalla`·PG 17.12·rev **001**·테이블 `alembic_version, layer, p1db02_migration_probe, spatial_ref_sys, topology`·격리 scratch 없음·역할 플래그(부여 없음). 라이브 `pytest tests/test_db_layer.py` → **50 passed, 2 skipped**(opt-in 미활성 격리 2·설계상; warning 1 비실패); 전체 스위트 → **120 passed, 2 skipped**(URL 주입). 격리 강제 실행: ①옵트인+URL 미설정 → 격리 2건 **failed**(44 passed/6 skipped) — 전제 미충족 비은폐 ②URL 설정(개발 DB) → 가드 **거부**로 2건 failed·왕복 미실행(안전 동작·표면화). 사후 스냅샷 = 사전 동일(rev 001·테이블 동일·scratch 없음) → **데이터·revision 불변 확인**. 런타임 health 객체 부재(재생성류 필요 — 사용자 결정, 이번에 변경 안 함). 임시 스크립트(세션분) 정리 완료; 이전 관찰 미출처 3건 §I 유지.

## L. 최종 갱신

- 갱신: 2026-11-16 — P1-DB-02B 완료: 라이브 통합 테스트 15 passed(라이브 4건 포함)·Alembic 온라인 왕복 검증·설정 보강(1a7af5a)·본 핸드오프 갱신(커밋 해시는 작업 보고 참조). 원격 `develop` = d385ddd 재확인 — 직전 턴(9b937e8) 대비 변동, 주체·시점 미확인(사용자 확인 권장). 핸드오프에 비밀정보 기록 금지 준수 — `.env` 실제 값 미기재.
- 갱신: 2026-11-16 — P1-DB-HARDEN-01 접수·읽기 전용 분석(코드 무변경, 커밋 없음): 현행 왕복 테스트 구조·핸들러 범위·compose·역할 권한 등 사실 기록과 격리/오류구분/운영 항목 **설계 방향**만 §K에 인계.
- 갱신: 2026-11-17 — 핸드오프 v8: 미커밋이던 P1-DB-HARDEN-01 ①·②를 린트 정리→기본 검증(92 passed/8 skipped, 실패 0)→로컬 커밋(6121953, +341/−25). 원격 `develop` = 65f30e3 재확인(읽기 전용) — 로컬 트래킹과 동일 커밋, 이 세션 원격 조작 없음, 반영 경로 주체·시점 미확인(사용자 확인 권장). 핸드오프 v1 '원격 develop 부재' 기재 이후 반복 관찰된 원격 변동 계열 — 임의 정리 금지. 비밀정보 비기록 준수 — `.env` 실제 값 미기재.
- 갱신: 2026-11-17 — 핸드오프 v9: ③ 마무리 커밋(6c83a71 `docker/compose.yaml` healthcheck — config 파싱 확인·런타임 미검증; b216e8d `Docs/LOCAL_DEV.md`). 로컬 `develop` = 원격 `develop`(=65f30e3, 이후 284150f로 전진 확인 §C) 대비 커밋 5개 앞섬(6121953·2e87668·6c83a71·b216e8d·284150f, 미push); push/PR/병합/deploy 미실행(승인 범위 밖). 라이브 DB 재검증은 §J 6절차(필요 시·미실행). 비밀정보 비기록 준수 — `.env` 실제 값 미기재.
- 갱신: 2026-11-17 — 핸드오프 v10: 2차 리뷰 수정 2건 구현·기본 검증·로컬 커밋(8edd333·c3fd0e6; 기본 스위트 108 passed/8 skipped·Ruff 통과). 라이브 DB 전건·격리 실제 실행·컨테이너 health: Engine 접속 불가(현재 컨텍스트 엔드포인트 부재)로 보류·미실행 — 사용자 기동 시 §J 6절차로 재개; 컨테이너·볼륨·DB 무접촉. 원격 `develop` = 284150f 재확인(읽기 전용) — 로컬 2커밋 앞섬, 반영 경로 미확인. 비밀정보 비기록 준수 — `.env` 실제 값 미기재.
- 본 갱신은 develop 로컬 커밋으로 반영(커밋 해시는 작업 보고에 명시). 핸드오프에 비밀정보 기록 금지 준수 — `.env` 실제 값 미기재.
- 갱신: 2026-11-18 — 핸드오프 v11: 최종 검증 절차 시도 기록 — 비-DB 회귀(Ruff·기본 pytest 108 passed/8 skipped, 실패 0) 통과; 라이브 검증은 Docker Engine 3회 재시도 미도달로 전면 보류·미실행(설치·재설치·컨텍스트 변경 없음, 컨테이너·볼륨·DB 무접촉) — 사용자 기동 후 §J 6절차 재개. 라이브 `ls-remote`: 원격 `develop` = 1a438e5(로컬 HEAD 동일; 직전 보고 284150f에서 전진 — 주체·시점 미확인). `%LOCALAPPDATA%\Temp\opencode` 출처 미확인 진단 스크립트 3건 관찰·미접촉. 비밀정보 비기록 준수 — `.env` 실제 값 미기재.
- 갱신: 2026-11-18 — 핸드오프 v12: P1-DB-HARDEN-02 안정화 항목 구현·기본 검증·커밋(77140e0·4dcf7ae; 문서 커밋 b1e2db0·2ed9b31·50738e3; Ruff 통과·기본 pytest 114 passed/8 skipped, 실패 0; 옵트인 강제 실행 시 전제 미충족·연결 실패가 skip 아님=failed로 확인). 라이브 항목은 당시 Engine 미도달로 보류·미실행(컨테이너·볼륨·DB 무접촉). 원격 `develop` = 59fe67b 재확인(읽기 전용; 2026-11-18) — 로컬 4커밋 앞섬(77140e0·4dcf7ae·b1e2db0·2ed9b31). 비밀정보 비기록 준수 — `.env` 실제 값 미기재.
- 갱신: 2026-11-22 — §N 추가: P1-DATA-01 검증 라운드 — P0 격리 페이즈 단언, 신규 스크래치 PostGIS 전제, 공간 인덱스 정합(ORM `spatial_index=False`·002 `ix_stores_location_gist` 통일), 가드 문서화·DB-free 단위 테스트; ruff 통과·pytest 130 passed/8 skipped(오프라인); 라이브 게이트(Engine 가용→npipe 부재 1회 확인) 상태. (커밋: 작업 보고 참조)
- 갱신: 2026-11-27 — P2-STORE-01: StoreDiscovery 최초 구현(로컬·DB-free): `app/discovery/` 계약·공급자 인터페이스·실행 로직·합성 공급자, `tests/test_store_discovery.py` 44 passed·8 skipped(전체 기본 스위트 194 passed/8 skipped — DATABASE_URL 미설정 6·opt-in 격리 2, warning 1 기존 non-fatal), Ruff 통과·포맷 정상; 물리 스키마·실제 공급자 연동 없음(별도 승인 사안). git: 로컬 전용 커밋, `b28e576` 이후 로컬 시리즈(커밋 ID는 작업 보고). 핸드오프 v21 반영.
- 갱신: 2026-11-28 — P2-STORE-02: 페이지네이션 안전성(공급자별 방문 토큰 추적·반복/순환 감지 시 중단+이슈, 명시적 `page_budget` 상한)·개별 `ProviderPlace.provider_id` 페이지 사전 검증·상태 판정표 정합(예산 소진·후속 페이지 실패 시 기존 확보 후보 유지) 수정 및 회귀 테스트 추가 — 로컬·DB-free(테스트 추가분 포함 **204 passed, 8 skipped** 전체 스위트, Ruff 통과); 물리 스키마·실제 공급자 연동 없음. git: 로컬 전용 커밋(4492843, 작업 보고).
- 갱신: 2026-11-28 — P2-STORE-03: 실행 상태 판정 수정(공급자 범위 완료와 유효 페이지 확보 분리 — 유효 페이지 0·정상 완료 0·실패/미완료 존재 시 FAILED, 정상 완료 범위/유효 페이지 존재 + 일부 미완료 시 PARTIAL, 전원 권리 차단 시 RESTRICTED, 빈 유효 페이지는 정상 처리로 계상; 공용 Enum 재사용·새 값 없음) + 공급자 조사·연동 타당성 문서 `Docs/P2-STORE-03-provider-evaluation.md` 로컬 작성(읽기 전용 조사: 공식 개발자 문서·약관 링크·라이선스·공공데이터 정책 페이지 중심; 카카오 문서·공시 쿼터/요금 일부, OSM/ODbL·OSMF 정책·Overpass, 공공데이터포털 정책 페이지 직접 확인 / 네이버 지역검색·상권 데이터·인허가 데이터셋 항목·약관 원문 다수 미확인으로 표기; 실제 API 호출·키 발급·계정 생성·크롤·대량 다운로드·유료 사용·공급자 확정 없음). 회귀 테스트 포함 로컬 기본 스위트 205 passed·8 skipped·1 warning(기존 non-fatal), Ruff 통과. git: 로컬 전용 커밋(커밋 ID는 작업 보고).

## M. P1-DATA-01 — 1차 도메인 스키마 구현(2026-11-21, 로컬·미적용)

**사용자 티켓 기준: develop `cabc15a` 대비 구현 진행, develop 로컬 커밋 시리즈(해시는 작업 보고 참조).** HANDOFF보다 현재 코드·사용자 지시 우선; 충돌 발견 없음 — 초판 초안의 "같은 티켓 도메인 신설 안 함" 서술은 본 티켓으로 superseded(초안 §8 표기).

**M.1 확정 설계(요약)** — brands / stores(nullable brand FK, category, operational_status, nullable geography(Point,4326)+GiST) / store_aliases(alias, valid_from/to+범위 CHECK) / sources(channel_type, canonical_url, collection_permission=공유 Enum, permitted_method) / source_links(source + **브랜드 또는 매장 중 정확히 하나** CHECK, identity_status=공유 Enum) / source_evidence(evidence_type, evidence_ref, verified_at). 기반: `Docs/DATA_MODEL.md` §2–§4·§6; 공유 Enum `SourceIdentityStatus`/`CollectionPermissionStatus`는 `app/contracts/enums.py`(ENGINE_SPEC §2) 재사용. 논리→물리 차이표: 초안 문서 §8.

**M.2 산출물(로컬 작성·미적용)** — `app/db/models.py`(ORM), `alembic/versions/002_p1data01_domain_tables.py`(drop 검증 프로브 `p1db02_migration_probe` + 6 테이블 + FK/UNIQUE(없음 — URL 정규화 미확정)/CHECK/인덱스; downgrade=스키마 역복원+프로브 형태 재생성, **행 미복구** 명문화), `tests/test_domain_models.py`(구조 검사 9건), `alembic/env.py`(모델 등록 import), `requirements.txt`(geoalchemy2 핀), 문서: 초안 상태·차이표·최소 확정안/확장 방침. ※ 검증 전용 프로브뿐이던 `stores`/`brands` 등은 **001에 없음** → 신규 생성.

**M.3 격리 가드 정책 수정(§3 완수)** — 앵커(로컬 루프백 DB, `4ddalla` 허용)와 마이그레이션 대상(스크래치) 분리; 스크래치=런타임 UUID 생성; 실행 직전 URL 재검증; 생성·업그레이드·다운그레이드·삭제 전부 스크래치 검증; 서버 식별·루프백 피어·CREATE/DELETE 권한 사전 점검; 실패 시 정리·잔존 확인; 불확실 시 미시작. `_PROTECTED_DBNAMES` 단순 삭제 아님 — 앵커 허용+타깃 스코프 강제로 재설계. 테스트 갱신·추가: 앵커 허용, 스크래치 명명·비충돌, 비루프백/비표준/미해석 거부, 모드/skip 의미론, 무결성·기계론 유지.

**M.4 검증(실측 구분)** — `ruff check` All checks passed; 포매트(본 티켓 파일만); DB-free `pytest -q` **131 passed, 8 skipped**, 1 warning(기존 non-fatal; 11-23 라이브 검증 후속 편집 포함). 오프라인 `alembic upgrade head --sql` **rc 0**: 6 CREATE TABLE·프로브 DROP·gist·FK 6·CHECK 4 방출 확인. **미실행(환경)**: 격리 강제 실행·개발 DB 스냅샷·헬스 조회·002 라이브/개발 DB 적용 — 11-23 시도에서 가드 피어 정책 불일치로 차단(§N.3). **미해결**: 격리 왕복·적용 판단은 검증 조건+사용자 결정 대기.

**M.5 결정 게이트/미확정** — (i) 격리 왕복 → (ii) 개발 DB 사전점검(프로브 데이터·스키마 대조; 이탈 시 중단) → (iii) 적용 여부(사용자). 도메인 사전 통제(category/channel/operational/evidence 등)·정규화 URL 규칙·별칭 중복·삭제 정책 세부는 초안 §9 미확정 유지 — 본 구현에서 임의 확정 없음. 컨테이너 health 재생성은 11-19 기록대로 사용자 결정(볼륨 무사용 재생성 경로 검토, 타 프로젝트 무변경).

## N. P1-DATA-01 검증 라운드 — 코드 리뷰 후속 수정·라이브 게이트(2026-11-22~24, 로컬)

**N.1 수정 내용 — 로컬 커밋 `b325b30` 및 11-23 잔여 편집(커밋 해시는 작업 보고 참조)**: 11-23 잔여: URL 문자열 렌더 계약 테스트·`current_database()` 동일성 검증·피어 타입 정규화 + 신규 마스킹 테스트.
- **P0**: `_isolated_roundtrip` 페이즈 단언 — 001 업: 프로브 존재·rev 001 → head: 프로브 제거·도메인 6·002 → 001 다운: 도메인 제거·프로브 스키마 복원·rev 001 → head: 002 재확인; `stores.location` GiST 인덱스 정확히 1개(`ix_stores_location_gist`) 단언; 스크래치 드롭·잔존 0 확인. 테스트 구조상 스크래치 전용 — 개발 DB 대상 `downgrade base` 경로 없음.
- **P1**: 신규 스크래치 PostGIS 활성화 단계 추가(`_enable_postgis`; 실패 시 중단·권한 상승 없음 — DDL 전제조건, 문서화). 공간 인덱스 정합: ORM `Geography(..., spatial_index=False)`로 GeoAlchemy2 암시 인덱스 비활성·명시 인덱스 1개, alembic 002 컬럼도 `spatial_index=False`·인덱스명 `ix_stores_location_gist` 통일(001 불변, downgrade도 동일명).
- **P5**: `_check_live_server` 문서화(NULL=로컬 소켓 허용, 브리지/비공개 peer는 프로젝트 귀속 불가로 거부 — 불확실 시 미시작 유지) + DB-free 단위 테스트(루프백/NULL 수용, 비공개 peer 거부 시 주소 비결출, 서버 식별·CREATE 권한 부재 거부). 가드 약화 없음.

**N.2 오프라인 검증(실측)** — ruff All checks passed; 수정 파일 포맷 통과; 오프라인 `alembic upgrade head --sql` rc 0: 도메인 6 CREATE·프로브 DROP·`CREATE INDEX ix_stores_location_gist` 1건, 암시 `idx_stores_location` 없음. `pytest -q` **150 passed, 8 skipped**, 1 warning(기존 non-fatal; skip 구성: DATABASE_URL 미설정 6·opt-in 격리 2).
(2026-11-27: 이후 P2-STORE-01 DB-free 테스트 44건 추가로 기본 스위트 **194 passed, 8 skipped**, 1 warning(기존 non-fatal).)

**N.3 라이브 게이트 — 11-23~26 시도 경과·최종 결과** — 11-23~24: 가드 피어 정책 불일치(`inet_client_addr()`=`172.18.0.1` 브리지 게이트웨이·`IPv4Address` 객체) 및 Engine 플래핑으로 중단 — 조건부 허용 구현(§N.1)·DB-free 단위 검증 통과, 라이브 메타데이터 양성 확인·미도달, 스크래치 미생성·잔존 없음·개발 DB 불변, 002 미적용. 11-25 재구성: **제한 조건 전부 성립 — 프로젝트 컨테이너·이미지·Compose 프로젝트/서비스·게시 바인딩·게이트웨이 양성 확인 후 `_isolated_roundtrip` 라이브 통과(rc 0)** — 격리 왕복 001→002→001→002·도메인 6·FK/CHECK 위반(SQLSTATE·constraint_name 단언)·geography/ST_DWithin·단일 GiST·ORM 메타데이터 대조·삭제·잔존 0·개발 DB 사전·사후 불변 — 실전 검증에서 제약 테스트 문법(소스 UUID)·geography 단언 결함 발견·수정(§2/§N.2). 11-25 통합 테스트 **77 passed, 2 skipped**(opt-in 격리 2 = 기본 비활성; 1 warning 기존 non-fatal), 사전 게이트 OK → **(로컬 백업: 컨테이너 `pg_dump` 커스텀 덤프 + `pg_restore --list` 확인) → `upgrade head`(다운그레이드 미사용) → 사후 전부 OK**: rev **002**, 도메인 6테이블, 프로브 삭제, 단일 `ix_stores_location_gist`, FK(1/1/3/1)·CHECK(0/1/2/0 — stores CHECK 없음은 설계), `alembic_version`=1·`spatial_ref_sys`=8,500(관측 차원), ORM 부분집합, 단일 리비전 행, 데이터 무변경. 11-26 말미 Engine 재단절(flapping)로 **컨테이너 상태·health 재확인만 미완**(데이터·볼륨 불변; 적용 검증엔 영향 없음 — 적용·검증은 연결 안정 시점에 수행·확인됨). `docker/.env` 이름만 확인(값 비노출).

**N.4 다음/사용자 확인** — ① 조건부 허용 정책: **승인·구현·DB-free 검증 완료**(메타데이터 양성 확인 시에만 피어 허용, 하드코딩·대역 일괄·원격 자동 허용 없음) → 11-25 라이브 격리 왕복·통합 테스트·사전 게이트·백업·002 적용·사후 검증 **전부 통과** ② (선택) Docker 재기동 시 컨테이너·health 상태 재확인 — 적용 검증엔 불필요(완료) ③ push 여부 결정(로컬 전용 커밋, 기본 미실행) ④ (사용자 결정) P1-DATA-01 종료 선언·StoreDiscovery 등 다음 서비스 기능 착수 — 티켓 목표(전체 검증·적용) 충족 ⑤ 원격 ref: 최근 확인 `9a7ecd5`·로컬 추적 `2150225`·HEAD `2a2b856`(시간순·세션 중 불변, fetch·push 없음).
**2026-11-27 재확인(⑤ 정정)**: 로컬 `develop`=로컬 추적 ref `origin/develop`=`b28e576`; 네트워크 원격 값은 이 세션 미조회(`미확인`). 이 세션 fetch·push·원격 쓰기 없음; 원격 대비 로컬 선행 여부는 재확인 필요(관측치: 추적 ref 기준 count 0).
- 갱신: 2026-11-23 — §N.3: 최종 실DB 검증 시도 — 읽기 전용 사전점검·서버/컨테이너 식별·PostGIS/권한 확인; 격리 왕복은 가드 피어 정책(루프백/NULL)과 Docker 게시 포트 토폴로지(관측 `172.18.0.1`·`IPv4Address`) 불일치로 차단 → 스크래치 미생성·잔존 없음·개발 DB 불변·002 미적용. URL 렌더 계약·`current_database()` 검증·피어 정규화 테스트 추가. 게이트: 피어 정책 결정(사용자).
- 갱신: 2026-11-24 — §2 확정 테스트 문법 수정(소스 UUID 명시·FK/CHECK 검증 정확성: FK는 의도적 미존재 대상+유효 target, CHECK는 FK/NOT NULL 충족 상태에서 검사·SQLSTATE/constraint_name 단언·scratch 전용)과 geography 단언 수정(`geography(Point,4326)` 형식 단언) — 라이브 도달 시 결함 실전 발견·수정, DB-free 회귀 통과(pytest 150 passed/8 skipped). 라이브 재실행은 Engine 플래핑으로 일관성 완료 불가 — 메타데이터 단계 중단 시도(npipe 부재)·제약 단계 통과 후 geography 단언 실패 시도 혼재, 스크래치 미생성·잔존 없음·개발 DB 불변·002 미적용. 게이트: Engine 안정화 후 재시도. (커밋: 작업 보고 참조)
- 갱신: 2026-11-25 — §2 확정 테스트 문법 수정: 소스 UUID 명시·FK/CHECK 검증 정확성(FK는 의도적 미존재 대상+유효 target, CHECK는 FK/NOT NULL 충족 상태에서 검사·SQLSTATE/constraint_name 단언·scratch 전용)과 geography 단언 수정(`geography(Point,4326)` 형식 단언). 라이브 도달 시 결함 실전 발견·수정, DB-free 회귀 통과.
- 갱신: 2026-11-26 — 최종 실DB 라운드 종결: 사전 게이트 OK → 백업(컨테이너 pg_dump 커스텀 덤프 + `pg_restore --list` 확인) → `upgrade head`(다운그레이드 미사용, 로컬 전용) → 사후 검증 전부 OK — dev DB `4ddalla` rev **002**, 도메인 6테이블, 단일 `ix_stores_location_gist`, FK(1/1/3/1)·CHECK(0/1/2/0 — stores CHECK 없음은 설계), `alembic_version`=1·`spatial_ref_sys`=8,500(관측 차원), 잔여 스크래치 0(왕복 rc 0). 11-26 말미 Engine 재단절(플래핑)로 컨테이너·health 재확인만 미완(불변, 적용 검증엔 영향 없음).

## O. P2-STORE-01 — StoreDiscovery 최초 구현(2026-11-27, 로컬·DB-free)

- 범위: ENGINE_SPEC §3 입력(지역·중심점·800/1000m 반경·업종·허용 공급자)·출력(후보·공급자 외부 참조·중복 가능성·식별 근거·데이터 사용/보존 권한·실행 상태/구조화 오류) 계약을 Pydantic으로 정의하고, 교체 가능한 공급자 인터페이스·실행 로직·합성 테스트 공급자 구현. 실제 장소 공급자 선택(OPEN-001)·네트워크/비용·물리 저장은 범위 밖(미정/별도 승인).
- 파일: `app/discovery/`(`contracts.py` 계약, `providers.py` 프로토콜+합성 공급자, `coordinator.py` 실행 로직, `__init__.py` 재수출), `tests/test_store_discovery.py`(DB-free), `Docs/P2-STORE-01-data-model-review.md`(데이터 모델 검토 문서 전용 — DDL/리비전 없음).
- 계약 요점: 반경 800/1000만 허용·좌표 strict 검증(불리언·문자열 거부)·미지 필드 거부(공유 계약 기반); 후보 `candidate_id`는 엔진 생성 UUID(내부 엔티티 PK 아님), 공급자 외부 ID는 참조로만; 동일 공급자 외부 ID 반복 = 중복 신호, 동명 비병합, 공급자 간 중복 페어링 키 미정의(추정 금지); 미확인 데이터 사용권(UNKNOWN)은 후보 차단+이슈; 빈 결과=성공과 실패 구분; 공급자 오류/계약 위반은 이슈+상태(PARTIAL/FAILED), 부분성공 처리.
- 검증(2026-11-27): pytest `tests/test_store_discovery.py` 44 passed(수정 반영 후 최종 실행), Ruff check/format 통과. 데이터 모델 검토는 `Docs/P2-STORE-01-data-model-review.md`.
- 보호·정책: `ses1`·`Docs/draft.md` 미변경; 실제 공급자 선정·데이터 수집·저장·공개 없음; 신규 마이그레이션 없음; Docker 불필요(테스트)·컨테이너 무접촉; 비밀정보 비기록.

## P. P2-STORE-02 — StoreDiscovery 실행 안정화·공급자 연동 준비(2026-11-28, 로컬·DB-free)

- 범위: 페이지네이션 안전성 — 공급자별 방문 토큰 집합 추적, 토큰 반복(자기반복·순환) 감지 시 해당 공급자 pagination 중단+구조화 이슈(코드 `pagination.token_repeat`), 공급자별 페이지 호출 예산 `StoreDiscovery(..., page_budget=...)` 명시 설정(정수 ≥1 또는 None=미적용; 실제 공급자 한도는 미정 — OPEN-001, 기본 미발명), 예산 소진 시 `pagination.budget_exhausted`(retryable) — 두 경우 모두 기존에 검증된 후보는 유지. 공급자 응답 검증 — 페이지 메타데이터(`provider_id`/`contract_version`)에 더해 개별 `ProviderPlace.provider_id` 일치 검사, 페이지 단위 원자 검증(검증 전 후보 확정 금지, 타 공급자 매장 혼입 거부). 상태 판정표 정합 — SUCCESS(전 범위 정상 완료·0건 포함)/PARTIAL(일부 완료+일부 미완료: 오류·권리·예산·토큰)/RESTRICTED(전원 권리 차단)/FAILED(정상 완료 범위 없음) — 신규 Enum 값 추가 없음.
- 검증(2026-11-28): 신규·기존 테스트 **204 passed, 8 skipped, 1 warning(기존 non-fatal)**, Ruff check/format 통과. 대상: 반복 토큰, 다중 토큰 순환, 예산 소진·예산 내 완료·예산 값 검증, 매장 provider_id 불일치(페이지 거부·후보 미확정), 1페이지 성공 후 실패 시 기존 후보 유지+부분성공 구분, 전원 권리 차단, 요청 업종 전달(불변).
- 잔여: 실제 공급자 세부 이용 권한·약관/호출한도 대조(전략·주력 선정 승인 후유증; OPEN-001 세부 미확정), 공급자별 한도 의미 확정, 업종 분류 체계 미확정(요청/반환 업종 일관성은 분류 결정 전 일반 검증 불가 — 요청 그대로 전달), 물리 스키마/Alembic 리비전(별도 승인 티켓) — **2026-11-30 P2-STORE-05에서 국소 구현·DB-free 검증 완료, 2026-12-01 PART A에서 계약 확장·게이트/정책·격리·영로 구현·실시간 검증·개발 DB 004 적용까지 완료(§S·LONG-RUN-01)**. 추가 안정화 티켓 임의 생성 없음.

## Q. P2-STORE-03 — 공급자 조사·연동 타당성 평가(2026-11-28, 읽기 전용) + 상태 판정 수정

- 실행 상태 판정 수정: 공급자 범위 완료와 유효 페이지 확보를 분리 — 유효 페이지 0·정상 완료 0·실패/미완료 존재 시 `FAILED`; 정상 완료 범위 또는 유효 페이지 존재 + 일부 미완료(오류·권리·예산·토큰) 시 `PARTIAL`; 전원 권리 차단 시 `RESTRICTED`; 빈 유효 페이지는 정상 처리로 계상. 공용 Enum 재사용·새 값 없음. 첫 페이지 성공 후 후속 실패·후속 토큰 반복·예산 소진 케이스는 PARTIAL로 정정됐고 회귀 테스트로 고정.
- 요구사항 기록: 실제 네트워크 공급자 연동 시 유한한 호출 예산이 반드시 필요 — 코디네이터는 명시 설정 `page_budget`(정수 ≥1 또는 None=미적용) 제공, 합성 공급자·기존 DB-free 테스트엔 불필요한 기본 제약 미추가; 실제 공급자별 수치는 조사·승인 전 임의 설정 금지(미확정).
- 산출물: `Docs/P2-STORE-03-provider-evaluation.md` (조사 목적·기준 / 기술 비교표 / 권리 비교표 / 공식 출처·근거 / 전략 A·B·C·D 비교 / 인터페이스 적합성 / 비용·운영 위험 / 데이터 모델 영향 / 추천 후보·근거 / 미확인·승인 필요).

## R. LONG-RUN-06 — 매칭·발행 엔진(2026-12-02, 로컬·합성)

- 범위: `PromotionValidator`의 필드별 증거·콘텐츠 바인딩·무결성 재검사, OCR 결과-이미지 일치 검사 및 저신뢰 전달, 처리 권한 게이트(`ProcessingPreflight`)와 외부 AI 전송 목적 분리, `StorePromotionMatcher`, `PublicationService`.
- 계약: matcher는 `CONFIRMED`/`UNCERTAIN`/`EXCLUDED`만 반환하며 `VALIDATED`가 아닌 후보는 확정하지 않는다. publication은 `CONFIRMED_LIST`/`UNCERTAIN_LIST`/`UPCOMING_LIST`/`HIDDEN`을 구분하고, `CONFIRMED_LIST`에서만 raw OCR·모델 응답·내부 이슈를 배제한 projection을 생성한다.
- 통합: `tests/test_promotion_engine_pipeline.py`는 `ContentEvidence → PromotionExtractor → PromotionValidator → StorePromotionMatcher → PublicationService`를 합성 콘텐츠로 실행하고, 다른 버전/다른 콘텐츠의 후보 재사용을 거부하는지 확인한다. 실제 DB/외부 호출은 없다.
- 영속성: `Docs/LONG-RUN-06-publication-persistence.md`는 `promotion_revisions`, `validation_results`, `store_promotions`, `publication_records`를 포함한 미래 스키마와 006/007 분리 순서의 설계 기준이다. 그 뒤 LONG-RUN-07에서 두 추가형 revision을 실제 구현·적용했으며, 세부 범위와 아직 물질화하지 않은 예약 테이블은 아래 §U에 기록했다.
- 경계: 매장 이벤트의 실제 공개 상태, 공개 API, 매장 전시용 저장은 구현하지 않았다. `publish_now` 같은 나머지 미정 표시·승인 정책은 `OPEN-004` 결정 영역으로 남는다.
- 보호·검증: 실제 매장명·주소 없이 합성 fixture만 사용했다. `ses1`/`Docs/draft.md` 무변경. DB-free와 라이브 DB 검사는 모두 실패 없이 끝났으며, 신규 릴리스/README는 추가하지 않았다.
- 확인분(2026-11-28): ODbL·OSMF API/타일 정책·Overpass 인스턴스 정책·공공데이터포털 정책(이용허락·공공누리·현행화 의무) 직접 확인; 카카오 개발자 문서(REST 장소검색 스펙·공시 쿼터/요금·무료 쿼터 조건 — 값은 변동 가능 고지) 직접 확인. 미확인으로 남긴 것: 네이버 지역검색 전 항목(공식 문서 직접 확인 실패), 상권 데이터·지방행정 인허가 데이터셋 항목/주기/좌표/분류/이용허락(포털 데이터셋 단위 확인 실패), 약관 원문(카카오 비즈니스/서비스 약관 등), 실제 커버리지·정확도·현행성(실측 안 함), 외부 ID 안정성.
- 결정 상태: 공급자/전략 **미확정**(DECISIONS OPEN-001 유지) — 전략 A·B·C·D 비교와 추천 후보·근거는 문서 §5·§9, 최종 선택·우선순위는 사용자 승인 사안. 어댑터·키 등록·물리 저장 기반은 2026-11-30 P2-STORE-05/06 + 2026-12-01 PART A로 로컬 구현·실시간 검증·개발 DB 004 적용까지 완료(키 등록·실연동·약관/권한 대조·JSON 실측·업종 맵핑·예산 수치·POC는 별도 승인·후속 — §S·LONG-RUN-01).

## R. P2-STORE-04 — 공급자 선정 확정 및 매장 데이터 저장 설계(2026-11-28, 읽기 전용 조사 + 설계 초안; 저장 기반 구현은 2026-11-30 P2-STORE-05)

- 승인 기록: 공공데이터 우선 전략·주력 공급자(소상공인시장진흥공단 상가(상권)정보 API) 선정 승인 → DECISIONS OPEN-001 갱신(전략·주력까지; 세부 이용 권한·미지 항목 별도).
- 산출물: `Docs/P2-STORE-04-provider-design.md` — 공식 API 기술 명세(공공데이터포털 페이지 직접 조회: 베이스 URL·오퍼레이션·형식·메타데이터·반경/페이지 초안)·데이터 이용 정책 확정 준비(대부분 미확인, 외부 AI 기본 불허)·업종 매핑 초안(코드 미발명)·어댑터 설계(반경·pageNo 변환·스키마 매핑·좌표 검증·예산 분리·멱등; 설계 시점 구현 없음 — 2026-11-30 P2-STORE-05에서 어댑터·저장 기반 구현)·물리 데이터 모델 초안(`data_providers`·`data_usage_policies`·`provider_place_refs`·`place_observations` = 연동 필수 후보, `store_facts`·`store_identity_evidence` = 후속; 당시 Alembic 003·ORM·DDL 없음 — 11-30 작성·검증)
- 한계: 활용가이드는 2026-11-30 텍스트로 확보되어 P2-STORE-06 근거·매핑에 반영(사용자 제공 변환본·경로 참조; 원본 재배포 조건 별도 확인 대상); 네이버 지역검색·상권 데이터·지방행정 인허가 데이터셋 항목/주기/정책 미확인; 약관 원문·데이터셋 정책 대조, 실제 커버리지·정확도·검색 완전성 미검증; 실API 호출·실데이터 수집 0회(P2-STORE-06·PART A).

- 다음(2026-12-01 갱신): 공급자 세부 이용 권한·약관 대조 → 인허가 데이터 조사·활용 설계 → 실연동·가이드 미확인 항목 해소(JSON 래퍼·예산 수치·업종 맵핑·ID 체계 등) → 서현역 POC 준비. 실제 API 호출은 전 구간 0회 유지.

## T. LONG-RUN-05 — 콘텐츠 증빙·추출·검증 (2026-12-02)

- PART A — `app/promotion/content.py`: `ContentEvidence`(HTML/텍스트 블록의 불변 ID·정규화 해시·이미지 참조·공식성/수집/목적 권한·`ContentVersionRef`와 호환되는 `content_hash`), `ContentAccessGrant`, `ContentRepository` 프로토콜, `InMemoryContentRepository`를 정의했다. `verify_content_integrity`는 블록과 이미지 해시로 선언 해시를 재계산한다. 파일을 열지 않는 합성 저장소이며, 기존 `SourceMonitor`의 URL/본문 게이트나 `ContentVersionRef`는 수정하지 않았다.
- PART A — `Docs/LONG-RUN-05-content-evidence-persistence.md`: `content_versions`/`content_access_events` 감사 분리, `extraction_runs` 멱등성 키(`content_hash`＋version, schema, extractor, model, model_version), `extraction_candidates`의 후보/원본 분리, 재시도·중단·권한 철회·보존기간 정책을 정리한 **설계 문서**다. **신규 Alembic revision·DDL·ORM은 만들지 않았으며 적용도 하지 않았으므로 이 문서는 구현 완료 선언이 아니다.**
- PART A — `app/discovery/permission_gate.py`: `SourceDiscovery`가 `SearchPermissionGate.allows()`를 호출 전에 확인해, 거부된 공급자의 `search`를 아예 호출하지 않는다. 거부 사유는 `source.search_permission_denied`로 기록되며, 하나라도 차단되면 `PARTIAL`, 전부 차단되면 `RESTRICTED`로 본다. `PolicySearchPermissionGate`는 기존 `resolve_provider_purpose`를 재사용하며 `PURPOSE=COLLECTION`만 별도로 요청한다. 후보 수준의 `source.permission_not_allowed`와 이 게이트의 거부 코드는 서로 다른 계층이다.
- PART B — `app/promotion/extraction.py`: evidence를 로드하고 `VERIFIED`/`ALLOWED`/`PROCESSING`을 모두 확인한 뒤 SHA-256을 검증하고, HTML/텍스트 정규화만 수행한다. 사진은 선택적 OCR(`OcrProvider`)을 거치며, OCR 예외는 `extraction.ocr_unavailable`로 남기되 텍스트 경로는 삭제하지 않는다. 구조화 모델 인터페이스는 `ExtractionModelRequest`/`ExtractionModelResponse`이고 `ScriptedExtractionModel`은 합성 테스트 구현이다. 실제 모델은 한 번만 호출되며, 0-후보 결과는 `SUCCESS`(비프로모션)이다.
- PART B — 추출 후보의 ID는 엔진이 생성하고 모델은 그것을 신뢰하지 못한다. 짧은 `final` 같은 모델 단어는 가짜 후보가 아니라 draft의 필드이며, 같은 이름의 페이로드 필드도 계약에 없다. 한 응답 안의 동일한 초안은 후보 목록에서 한 번만 남는다.
- PART C — `app/promotion/validation.py`: `VALIDATED`/`REVIEW_REQUIRED`/`REJECTED`를 분리한다. 수식은 정액/`원` 정수만 사용하고 비율 검증은 반올림하지 않은 정수 퍼센트 비교다. 미확인 정상가는 자동 REJECT가 아니며, 기간이 불충분한 경우는 `REVIEW_REQUIRED`로 유지된다. `VALIDATED`는 검증 결과일 뿐, 배포/매장 적용/공개를 자동 승인하지 않는다.
- PART D — `tests/test_source_pipeline_integration.py`에 기존 Store/read/SourceDiscovery/SourceMonitor 경로에 이어 `ContentEvidence` → `PromotionExtractor` → `PromotionValidator`를 붙인 라이브 통합 테스트를 추가했다. OCR/LLM 후보는 `Docs/LONG-RUN-05-ocr-llm-evaluation.md`에 기준만 남겼고, 실제 설치·모델 호출·정확도 측정은 하지 않았다. 새 OCR/LLM 공급자나 외부 API는 이번 티켓의 선택 사항이 아니다.
- 결과(확인된 명령): `.venv\\Scripts\\python.exe -m pytest -q` → **430 passed, 29 skipped**; 라이브 DB 포함 `run_db_tests.py` → **457 passed, 2 skipped**; `ruff check app tests scripts` → All checks passed. 프로덕션/실제 공급자/OCR/LLM 호출 0회이며, 새 Alembic revision·DDL/ORM 변경도 0이다.

## U. LONG-RUN-07 — 영속화·PostgreSQL 큐·개발 공개 API (2026-12-02)

- 범위: PART A 엔진 판정 보강(브랜드 identity 검증, 콘텐츠·항목 단위 증거 바인딩, 매장 운영 상태 `UNKNOWN`, 해석 가능한 시간대 범위가 없는 조건)과 PART B~E의 영속화·동기화 경계. 실제 OCR/LLM/웹 수집·공급자 호출은 추가하지 않았다.
- 영속화: **Alembic 006**은 `source_contents`, `content_versions`, `content_blocks`, `content_assets`, `content_access_events`, `extraction_runs`, `extraction_candidates`, `source_checkpoints`, `collection_jobs`, `collection_attempts`, `error_events`를 추가한다. **007**은 `promotions`, `promotion_revisions`, `promotion_items`, `promotion_rules`, `promotion_scopes`, `promotion_store_rules`, `promotion_evidence`, `validation_results`, `store_promotions`, `publication_records`를 추가한다. 두 개정은 모두 추가형이며 001~005는 수정하지 않았고, 기존 테이블·행 삭제나 강제 백필은 없다.
- ORM 등록: `app/db/models_persistence.py`와 `app/db/models_promotion.py`를 `app/db/models.py`에서 재출력(re-export)하여 애플리케이션 `Base.metadata`가 양쪽 모델과 모든 테이블을 포함한다.
- 큐: `app/promotion/queue.py`의 `JobQueue`는 `FOR UPDATE SKIP LOCKED`로 단일 작업을 leasing하고, 유한 lease·attempt·retry-delay를 갖는다. 성공은 `SUCCEEDED`, 실패는 재시도 여부에 따라 `RETRY_WAIT`/`FAILED`, 권한 거부는 `PERMISSION_BLOCKED`로 기록하며 외부 스케줄러·Redis·Celery를 도입하지 않는다. 통합 테스트는 동의 키 재등록, claim, 성공 종료 후 다른 worker의 불일치 claim 거부까지 실제 DB에서 확인한다.
- API: `app/promotions_api.py`는 저장소의 `find_published_projection` read 함수만 사용하는 별도 `/api/v1/promotions` 제품군이다. 기본 비활성이며 `4DDALLA_PROMOTIONS_API_ENABLED=1`일 때만 `app/main.py`에서 라우터에 포함된다. 읽기 전용이고 요청 경로에서 OCR·LLM·추출·검증·크롤을 실행하지 않으며, 출력 투영에서 `ocr_text`, `review_notes`, `policy_id` 같은 내부 필드를 제외한다. 반경은 800/1,000 m, `limit`은 1..200으로 제한하고, 좌표·반경 오류는 422로 정규화한다.
- 엔진 수정의 의미: 브랜드 ID가 후보·매장 중 하나라도 없거나 서로 다르면 명시적 포함 라벨이나 전국 범위만으로 `CONFIRMED`를 만들지 않는다. `PromotionValidator`는 콘텐츠 `content_id`/`content_version`/`content_hash`가 후보에 없거나 증거와 불일치하면 `REVIEW_REQUIRED`를 남기고, 품목별 `item_index`가 그 항목의 이름·가격·수량 증거와 연결되는지 검사한다. `PublicationService`는 운영 상태 `UNKNOWN`을 `HIDDEN`으로 승격하지 않고, 초 단위 HH:MM 범위로 해석되지 않는 시간대 조건이 있으면 가능하다고 단정하지 않고 `UNCERTAIN_LIST`로 보낸다.
- 개발 DB 검증: 005→007 적용 전 백업을 보관했고, 격리 DB에서 001→007→001→007 왕복을 별도로 통과시킨 뒤 개발 DB에 적용했다. 적용 후 `stores=3,755`, `place_observations=6,894`는 그대로이며 synthetic 통합 테스트의 임시 기록은 모두 rollback되어 `publication_records=0`, `sources=0`, `extraction_runs=0`, `collection_jobs=0`이다.
- 알려진 범위 제한: `promotion_items`/`rules`/`scopes`/`store_rules`/`evidence`/`validation_results`는 007의 예약된 물리 테이블이지만, 현재 쓰기 경로는 revision의 후보·검증 요약, `store_promotions`, `publication_records`만 기록한다. 따라서 이 구현은 콘텐츠-행사 N:M 연결(`promotion_sources`)이나 이벤트별 임시 테이블의 전체 이력을 아직 물질화하지 않는다. 실제 운영 공개·미검증 캠페인의 자동 게시·일반 제공은 하지 않는다.
- Git: 구현·테스트·마이그레이션과 문서는 `develop` 로컬 커밋으로 남기고, 원격 계보 재확인 뒤 §4의 일반 `origin/develop` 푸시 범위 안에서만 게시한다. PR 생성·main 병합·main 푸시·배포는 이번 작업에서 수행하지 않는다.

## AA. 2026-12-03 — CI-HOTFIX-01, EXAONE POC, 프랜차이즈 설계

### AA.1 CI / Pillow
- 실패한 실행 `46908925322`는 `9391d36`의 CI로, `tests/test_rapid_ocr.py`의 `from PIL import Image`에서 `ModuleNotFoundError: No module named 'PIL'`가 원인이었다.
- `requirements.txt`에 `Pillow==13.0.0` 한 줄만 추가했다. `rapidocr`와 `onnxruntime`은 선택적 런타임이므로 기본 의존성 목록에 추가하지 않았고, 어댑터의 지연 import 구조도 변경하지 않았다.
- 기존 `.venv`에 이미 설치되어 있던 패키지에 의존하지 않도록, 임시 Python 3.11 venv를 만들어 `pip install -r requirements.txt`를 수행한 뒤 `tests/test_rapid_ocr.py`를 실행해 4개 테스트가 모두 통과함을 확인했다.
- CI 성공 실행: `46914867010` (`f8aaab7246cb20b090a14a84d5196a719c98d0f7`, completed success) — https://github.com/Oh-JunTaek/4DDALLA/actions/runs/46914867010.
- `requirements.txt` 변경은 `f8aaab7`로 커밋되어 `origin/develop`에 fast-forward 반영됐다.

### AA.2 EXAONE adapter
- `app/promotion/exaone_extractor.py`는 `POST /v1/chat/completions`와 `k-exaone_v2.5` 모델을 사용하며, 문서에 없는 구조화 출력 파라미터를 임의로 보내지 않는다. JSON 계약은 프롬프트에 두고 응답은 `ExtractionModelResponse`로 엄격 검증한다.
- 오류는 연결/타임아웃/HTTP/401·403/429/빈 응답/잘림/JSON/스키마/예산 초과를 구분한다. 키·응답 본문은 예외 메시지나 진단값에 넣지 않는다. 재시도는 구현하지 않았다.
- 전환 지점은 `build_structured_extraction_model()`로 분리했으며, 알 수 없는 공급자는 Ollama로 자동 fallback하지 않는다.
- `tests/test_exaone_extractor.py` 11건 통과. `ruff check app tests scripts`와 변경 파일 포맷 검사도 통과했다. 이 테스트는 `post` 콜백만 주입하며 실제 네트워크를 사용하지 않는다.

### AA.3 합성 평가 (제한적 결과)
- `Docs/EXAONE-2.5-ADAPTER.md`와 `scripts/evaluate_exaone.py`로 `tests/fixtures/long_run_09_eval.json`의 합성 20개 사례를 실제 API에 요청했다. 요청 간 1초 지연, 동시 1개, 재시도 없음의 조건이었다.
- 결과: 12건 성공, 8건 실패. 실패 사례는 `synth-06`, `free-gift-01`, `time-window-01`, `day-rule-01`, `branch-limited-01`, `missing-year-01`, `two-events-01`, `small-print-01`이었다.
- 성공 12건의 평균 완료 시간은 31.36초(6.78–56.83초)였고, 누적 프롬프트 토큰은 6,679, 완료 토큰은 16,234였다. 제공된 응답의 `reasoning_tokens`는 모두 0이어서 추론 사용량으로 해석하지 않았다.
- 1차 실행의 항목별 평가 결과를 파일로 직렬화하는 과정에서 스크립트 버그가 발생해 해당 필드가 저장되지 않았다. 예산과 무재시도 원칙 때문에 답변을 다시 호출하지 않았고, 따라서 유효 후보 생성률·가격/조건 정확도·중복률·인용 근거율은 이 회차의 검증된 수치로 제시하지 않는다. 집계 함수는 이후 수정했으나, 이 회차의 점수는 소급 복원하지 않았다.
- 이번 평가는 합성 fixture만 사용했으며 실제 매장명, 고객 정보, SEMAS 원본, 실제 웹페이지는 전송하지 않았다.

### AA.4 사용권 / 데이터 제한
- `Docs/EXAONE-USE-RIGHTS.md`에 공식 이용약관(2026-11-09 시행)의 비상업적 이용 제한, 입력·출력의 학습 이용 조항, 개인정보 금지, API 키 보호 의무를 정리했다.
- 현 POC는 비상업적 평가로 한정하며, 제품의 상용 연동에는 별도 계약·승인이 필요하다. API 키는 저장소·문서·로그에 남기지 않았다.

### AA.5 브랜드 단위 수집 설계
- `Docs/FRANCHISE-COLLECTION-01.md`에서 매장 탐색·출처 검수·수집·추출·지점 적용의 책임 경계를 정리했다. 기존 `StoreDiscovery`, `SourceDiscovery`, `SourceMonitor`, `SourceRegistry`, `Collection worker`, `PromotionExtractor`, `StorePromotionMatcher`를 재사용하고, 신규 테이블이나 다단계 크롤러를 전제하지 않았다.
- 로컬 PostgreSQL의 읽기 전용 집계 결과 매장 3,755개 중 `brand_id`가 있는 매장은 0개였다. 스키마에 서현역 800m 서비스 영역을 표시하는 플래그가 없어, 이 값을 서현역 반경 집계로 해석하지 않았다. 집계는 개별 매장명·주소를 출력하지 않았다.
- 이 설계는 자동 만료·자동 재적용을 이미 구현한 기능으로 주장하지 않는다. 시기 조건의 재검증과 지점별 표시 권한은 별도 운영 규칙으로 남겼다.

### AA.6 검증 / Git
- DB-free 전체 suite: `516 passed, 39 skipped, 1 warning` (실패 0). 새 어댑터의 11개 단위 테스트와 기존 4개 RapidOCR 테스트를 포함한 clean venv 실행: `15 passed`.
- `ruff check app tests scripts`: 통과. `ruff format --check` 대상 변경 파일 3개: 통과. `py_compile`: 통과.
- 신규 외부 API·DB 마이그레이션·실제 수집은 없었고, PostgreSQL은 기존 읽기 전용 집계에만 사용했다.
- Git: 개발 커밋 `879a8c7`(어댑터·테스트·평가 도구·모듈 문서), `5a0c6e4`(권리·프랜차이즈 문서). 이 문서는 후속 핸드오프 커밋에서 갱신되며, 최종 원격 확인은 완료 보고에 기록한다.
- 잔여/미검증: EXAONE의 항목별 품질 점수는 이 회차에서 얻지 못했고, Ollama와의 동일 코퍼스 전체 비교는 수행하지 않았다. 실제 상용 연동과 `EXAONE_API_KEY`의 장기 운영은 별도 승인 사안이다.

## CC. 2026-12-03 — SOURCE-CLI-02 final integration
- 누락된 `source_poc.py`/CLI 변경은 새 기능을 만들지 않고 기존 POC 계약을 확정하는 데 집중했다. `review`는 이제 공식성·수집 권한 결정과 별개로, 호출자가 지정한 목적 결정만 `SourceAccessGrant`에 기록한다. 목적 보고서(`reviewed.purpose_decisions`)가 거부 결과를 포함하므로, `ALLOWED` 수집 허가만으로 저장·가공 등의 권한이 생기지 않는다.
- `collect_once`는 첫 번째 대기 작업을 무작위로 잡지 않도록 생성 직후의 `source_monitor` 작업 ID만 claim한다. 성공 시 실제 저장된 `ContentVersion`을 조회하고, `promotion.extract`의 멱등 키(`extraction:<version_id>`)로 후속 작업 ID를 반환한다. 실패 시에는 완료 상태를 성공으로 잘못 보고하지 않고 작업의 종료 상태와 오류 코드를 반환한다.
- 준비/검사 단계는 `inspect_source`와 기존 `url_safety_issue`를 유지하고, dry-run은 DB에 작업을 만들지 않는다. 등록/검토는 `Refresh` 없이 현재 세션 세션 상태를 반영하며, URL·UUID 입력 오류는 사용자 조치 가능한 `PocError`로 변환한다.
- `tests/test_source_poc.py`는 목적별 권한이 서로 자동 추론되지 않는지(허용/거부 및 재검토), 지정 작업만 claim하는지, 검토 단계 이후 실제 버전/후속 추출 작업이 연결되는지를 독립적인 DB 회귀 시나리오로 검증한다. DB가 없는 환경에서는 해당 테스트들이 명시적으로 skip되며, 이는 통과로 간주하지 않는다.
- DB-free 전체 suite는 이번 검토에서 `519 passed, 42 skipped`로 확인됐다(Python/Ruff 실행 환경 기준).
- 실제 DB 세션에서는 `DATABASE_URL`을 Git, 문서, 로그에 남기지 않았고, 테스트는 fixture 생성 후 rollback 하는 기존 패턴을 따른다.
- 이번 변경은 별도 아키텍처 재설계가 아니라 SOURCE-CLI-01의 POC 기능을 단일 목적지 흐름으로 마감하는 것이며, 외부 사이트·LLM·OCR·실제 매장 브랜드 연결을 수행하지 않는다.

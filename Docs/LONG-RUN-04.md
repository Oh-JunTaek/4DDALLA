# 4 DDALLA — LONG-RUN-04 진행 관리 (2026-12-02)

- 기준 브랜치: `develop`
- 기준 HEAD: `7e512f2` (기존 LONG-RUN-03 종료 지점)
- 성격: 이번 업무의 구현·검증 기록. 미확정 사항과 제품 정책은 사용자의 결정 사항으로 남긴다.
- 원칙: 아래 수치는 실제 개발 DB를 읽기 전용으로 집계한 결과다. 매장명·주소·외부 ID는 문서에 남기지 않는다. `SourceMonitor`는 네트워크에 접속하지 않으며, 실제 크롤링/검색 공급자 호출은 이 티켓에서 수행하지 않는다.

## PART 상태

| PART | 목표 | 완료 상태 |
|---|---|---|
| A | 실제 매장 DB 정합성 확인 및 필수 결함 수정 | 완료 |
| B | SourceDiscovery의 서비스 범위·출처 후보 구조 정리 및 OPEN-005 결정 자료 | 완료 (공급자 미선정·미호출) |
| C | SourceMonitor 최초 구현 | 완료 |
| D | 통합 검증·문서 갱신 | 완료 |

## PART A — 실제 매장 DB 정합성

### A.1 집계 검증

개발 DB의 `stores`, `provider_place_refs`, `place_observations`를 읽기 전용으로 집계했다. 조인 누락이 아니도록 `provider_place_refs.id`와 `place_observations.ref_id`를 먼저 명시적으로 결합하고, 중복 여부는 `UNIQUE` 제약과 별개로 `GROUP BY HAVING`/`COUNT(DISTINCT)`로 다시 확인했다.

| 항목 | 값 | 확인 |
|---|---:|---|
| `stores` 행 수 | 3,755 | 내부 UUID 기준 고유 매장 |
| `provider_place_refs` 행 수 | 3,755 | 외부 참조 행도 3,755, 저장과 1:1 |
| `place_observations` 행 수 | **6,894** | 배치 관측 행 |
| 관측 `(ref_id, batch_id)` | 6,894 | 둘 다 유일, 한 조합 중복 없음 |
| 관측 `(batch_id, ref_id)` | 6,894 | 이전 `UNIQUE(batch_id, ref_id)`와 일치 |
| `(provider_id, external_id)` 중복 | 0 | 공급자 외부 ID 단일성 확인 |
| `(provider_id, external_id, store_id)` 중복 | 0 | 매핑 단일성 확인 |
| 공급자 등록 행 | 1 | `semas` 단일 공급자 |
| 반경 800 m 고유 매장 | 3,139 | 제품 조회 경로와 일치 |
| 반경 1,000 m 고유 매장 | 3,755 | 제품 조회 경로와 일치 |
| 배치별 관측 | 3,139 + 3,755 = 6,894 | `longrun03…r800-01`, `…r1000-02` |

과거의 **6,555** 값은 `stores`·`provider_place_refs`·`place_observations` 및 명목상 중복 조합 중 어느 것과도 재현되지 않았다. 현재의 정확한 관측 행 수는 **6,894**이며, 이는 3,139 + 3,755라는 배치별 건수와도 정확히 맞다. 따라서 6,555는 보정 대상인 관측 행 총계로 사용하지 않는다. 6,555의 출처를 추정할 수는 없으므로 특정 감사 절차에 근거한 값으로 취급하지 않는다.

관측 행과 매장이 1:1이 아니라는 점도 확인했다. 동일 매장이 800 m 배치와 1,000 m 배치에서 두 번 관측된 결과이며, 관측 행을 매장 수로 표현하지 않았다. 예: `3,755 = 616 신규 + 3,139 기존 갱신`, `6,894 = 3,139 + 3,755`. 정확한 외래 키·배치·관측 시각을 노출하지 않고 집계만 기록한다.

### A.2 서비스 대상 업종 선별

현재 데이터의 `service_category` 컬럼은 6,894행 모두 공백/비어 있다. 기존 관측 이력을 덮어 쓰거나 새 수급으로 재수집하지 않기 위해, 확인된 공식 코드만 별도 매핑으로 해석한다.

| 공급자 원문 코드 | 확인된 범위 | 제품 분류 |
|---|---|---|
| 대분류 `I2` | 음식점 대분류 | `음식점` |
| `I2` / `I212` / `I21201` | 소분류 카페 | `카페` |
| `I2` / `I205` / `I20501` | 소분류 베이커리 전문점 | `베이커리` |

이 문서에서 **공식 분류 근거로 확인된 범위**는 해당 코드들이며, 그 외 `I2xx` 세부 코드는 임의로 하나의 제품 라벨로 승격하지 않는다. 원문 대분류가 `I2`인 경우는 음식 서비스로 넓게 포함하되, 카페·베이커리의 세부 코드가 아닌 다른 `I2xx` 코드는 "음식점"으로만 표시한다. 이는 "카페"나 "베이커리"라는 별도 제품 라벨을 발명하지 않기 위한 보수적 매핑이다.

관측 행 기준으로는 `I2` 1,606행, `I21201` 297행, `I20501` 13행이었다. 이는 관측 행 수이며, 아래 표는 내부 매장 UUID 기준 고유 매장 수다.

| 구분 | 관측 행 | 고유 매장 | 관계 |
|---|---:|---:|---|
| `I2` (음식 대분류) | 1,606 | 900 | 카페·베이커리 상위 집합 포함 |
| `I21201` (카페) | 297 | 166 | `I2`의 부분집합 |
| `I20501` (베이커리) | 13 | 7 | `I2`의 부분집합 |

중복을 단순 합산하지 않는다. 제품 노출 범위는 세 집합의 합집합으로 900개이며, 카페와 베이커리는 별도 라벨이지만 별도의 매장 풀이 아니다. 2,855개 매장은 확인된 대상 업종 외부로 분류된다. 기존 `service_category` 값은 수정하지 않았다.

PART B 이후 실제 SourceDiscovery 작업 대상은 이 900개(및 그 카테고리 세부)에 따라 결정되어야 한다. 현재 모듈은 분류 코드를 읽어 내보내는 순수 결정 규칙만 제공하며, 자동 재분류 저장은 하지 않는다.

### A.3 필수 결함 수정

1. **동일 데이터셋·동일 정책의 복수 적용**. `app/storage/policy.py::resolve_purpose`는 이제 `(dataset_identifier, policy_version)` 시그니처가 하나라도 둘이 아니면 차단할 뿐 아니라, **같은 범위·버전의 행이 둘 이상이어도** 정책 행 ID가 둘 이상이면 `policy.ambiguous`로 닫는다. 정상 UNIQUE 제약 아래에서는 하나의 행만 존재해야 하지만, 손상된 실행/주입 데이터에서도 "가장 최근 것 선택"과 같은 해석을 배제하기 위함이다. 회귀 시험을 추가했다.
2. **COLLECTION과 STORAGE의 분리 판정**. `app/storage/policy.py`에 `resolve_provider_purpose(...)`를 추가했다. 이는 공급자 상태·범위·적용창은 동일하게 보되, 호출자가 지정한 목적만 별도로 판정한다. 실제 배치 실행 경로에서는 `resolve_provider_rights`가 요구하는 STORAGE와 별도로 COLLECTION을 확인하며, 두 값 중 하나라도 허용되지 않으면 공급자의 `data_use`를 `UNKNOWN`으로 유지해 엔진이 검색 요청 전에 차단하도록 했다. 이 변경은 저장 단계의 `STORAGE` 게이트를 느슨하게 만들지 않는다.
3. **공급자 미존재 시 dry-run 오류**. `scripts/register_semas_policy.py`의 dry-run은 공급자가 없을 때 정책 조회에 `None`의 내부 ID를 사용해 실패했다. 이제 두 단계를 각각 "would create provider" / "would create policy version 1"로 보고하고 변경 없이 종료한다. 실제 실행(`--apply`) 경로는 `provider.flush()` 뒤에만 정책 FK를 설정한다.
4. **부분 성공과 완전 실패의 구분**. 배치 러너의 `PipelineReport`는 이제 `partial`과 `failed`를 각각 유지하며, CLI 종료 코드는 `0` 정상 / `1` 완전 실패 또는 전면 차단 / `2` 부분 성공으로 구분한다. 부분 실패가 성공 코드 0으로 보이지 않고, 완전 실패와 뭉뚱그려지지 않는다. 기존의 `budget.not_configured`, `registry.provider_missing`, `store.failed`는 실패 코드를 유지한다.
5. **예산 원장의 경로·고정**. 기존 예산 집행은 파일을 원자적으로 교체하면서도 사용량을 낮춰 쓰지 않는다. 이 작업에서는 원장 파일(`used=29`)을 재설정하거나 소비하지 않았고, 새 파일을 만들거나 이동·삭제하지 않았다. 이 작업은 공급자 호출을 하지 않았으므로 **누적 원장 29, 잔여 71**이 그대로다.

## PART B — SourceDiscovery 범위와 공식 출처 후보

### B.1 대상·전송 경계

- `app/discovery/service_scope.py`는 관측 행의 공급자 원문 코드만으로 서비스 범위를 판정하는 **읽기 전용 경계**를 만든다. 서비스 표시는 `SERVICE_DISPLAY` 게이트와 동일하지만, SourceDiscovery의 검색 요청은 별개의 외부 전송이므로 `SERVICE_DISPLAY`만으로 자동 허용되지 않는다.
- 실제 후보 구성은 A.2의 900개 매장(카테고리 세부 포함)에서 출발한다. 이 정합된 projection은 검색 쿼리를 자동으로 만들지 않는다. `app/source_link.py`의 `build_source_discovery_input(StoreView)`도 기존처럼 이름/주소만 넘기며, 허용된 표시 권한 밖의 필드는 전송하지 않는다.
- 본 작업에서는 외부 검색 공급자를 호출하지 않았고, 계정·키·비용도 발생시키지 않았다. 따라서 "허용 공급자·전송 목적·필드" 검사는 현재 코드의 저장 API가 아니라, 공급자 선택 전에 확인해야 할 **계약 조건**으로 문서화되어 있다. 공급자·목적·대상 필드가 확정되기 전에는 어떤 원본도 외부로 보내지 않는다.

### B.2 공식 출처 후보 구조

기존 `SourceCandidate`에 다음 **additive metadata**를 추가했다.

- `discovered_by_provider_id` — 후보를 발견한 검색 공급자. 후보의 동일성이나 공식성을 뜻하지 않는다.
- `channel_hint` — 공급자/호출자가 제공한 홈페이지·블로그·SNS 등의 단서. 이 역시 공식성 판정이 아니다.

후보에는 이미 `url`, `found_at`, `searched_terms`, `evidence`, `identity_basis`, `source_identity_status`, `collection_permission`, `requires_review`, `review_flags`, `url_safety_issue`가 있었다. `searched_terms`는 검색 질의를, `evidence`는 공급자 검색 힌트 또는 기존 공식 링크를 구분한다. **공식 홈페이지·공식 블로그·공식 SNS를 자동으로 구분하거나 동일시하지 않는다.** 제3자 게시물은 `SourceEvidenceKind.PROVIDER_SEARCH_HIT` 수준으로만 기록되며, 행사 확정의 증빙이 아니다. 동명 충돌과 정확 URL 중복은 각각 `review_flags`에 남고 후보 병합은 일어나지 않는다. 주소의 불일치를 자동 판정하는 단계도 없으며, 주소만으로 후보를 폐기/확정하지 않는다.

### B.3 OPEN-005 결정 자료

`Docs/OPEN-005-search-provider.md`에 후보를 최대 3개로 비교하고, 수동 공식 출처 등록 대안을 포함해 작성했다. 핵심 결론은 **현재 공급자를 확정하지 않는다**는 것이다. 무료 호출량만으로는 충분하지 않고, API 약관의 재저장·재배포·AI 전송 제한이 이번의 장기 모니터링 요구와 충돌한다. 후보 비교와 사용자 결정이 필요한 항목은 문서에 정리했으며, 이 티켓에서 실제 공급자 실호출·가입은 하지 않았다.

## PART C — SourceMonitor 최초 구현

`app/discovery/source_monitor.py`가 새 엔진이다. 이 엔진은 **source content 상태 기계**이지, 행사 판정 엔진이 아니다.

### C.1 입력·출력 계약

**입력** (`SourceMonitorInput`):

- `source_id` (내부 UUID), `store_id`/`brand_id` 선택적 링크
- `url`과 `channel_type`(단순 단서)
- `identity_status`, `collection_permission` (별개의 두 게이트)
- `method` (공식 API/RSS/HTML/WEBHOOK/MERCHANT_SUBMISSION 중 하나)
- `previous_state` (`content_hash`, `asset_hashes`, `observed_at`, `change_type`의 불변 체크포인트)
- `request_budget`: 이번 실행에 허용된 요청 수

**출력** (`SourceMonitorResult`):

- `status` (`SUCCESS`/`UNCHANGED`/`FAILED`/`RESTRICTED`)
- `change_type` (`NEW`/`UPDATED`/`ASSET_UPDATED`/`MISSING_FROM_LIST`/`UNAVAILABLE` 중 선택)
- `content_hash`·`content_type`·`asset_hashes`와 `observed_at`
- `requires_extraction` 및 content reference (`ContentVersionRef`)
- 후속 추출 신호(content hints)와 구조화된 `issues`

`ContentVersionRef`는 해시, URL, media type, 자산 해시, 관찰 시각을 담는 안정적인 참조다. 콘텐츠 본문 전체를 공개 API로 반환하거나 DB의 새 테이블로 저장하지 않는다. 새 본문이나 새 자산이 관측된 경우에만 `requires_extraction`이 true이며, `UNCHANGED`는 후속 추출을 트리거하지 않는다.

### C.2 수집 자격·안전 경계

수집 전에 다음이 모두 확인되어야 한다.

1. `identity_status == VERIFIED`
2. `collection_permission == ALLOWED`
3. `url_safety_issue(url) is None` (static, no DNS)
4. `method` in the supported subset
5. positive `request_budget`

이 중 하나라도 실패하면 `status=RESTRICTED`와 구조화 이슈만 남기고 fetch를 시도하지 않는다. "검증된 공식 출처"라는 조건은 호출자 주석이 아니라 엔진의 방어선으로 강제된다.

향후 실제 전송 계층의 경계는 타입에 명시되어 있다. `ContentFetcher.fetch(ContentFetchRequest)`는 `max_bytes` 상한을 받으며, 운영 구현에서는 DNS 재바인딩, 사설 주소, 왕복 redirect, content-type, 압축, 실제 body 크기를 추가로 검증해야 한다. 이 티켓의 합성 경계는 결정적이며 네트워크를 사용하지 않는다. 현재 모니터는 정적 URL 안전성, redirect 목적지 안전성, content type과 byte ceiling만 검사하며, 임의의 raw URL fetch를 외부에 노출하지 않는다.

### C.3 Change detection

- Normalize HTML (strip comments/script/style, collapse visible whitespace) or plain text.
- SHA-256 canonical body; asset hashes are collected separately and sorted.
- `NEW` first observation; `UPDATED` changed body; `ASSET_UPDATED` body unchanged but asset set changed; `UNCHANGED` both unchanged.
- A new or changed body/asset sets `requires_extraction=True`; both are captured by `ContentVersionRef`.
- `FAILED` (HTTP/provider/parse/safety) yields `change_type=None`; it is **not** `MISSING_FROM_LIST` and is not a conclusion that the event ended. `MISSING_FROM_LIST` remains reserved for a later list-aware source and can be emitted only by an explicit list comparison.
- Same content hash does not create another extraction request; a repeated identical observation is `UNCHANGED`.
- A transient network/HTTP failure does not delete or overwrite the previous checkpoint; the caller may keep the prior state and retry.

### C.4 Extraction handoff

`ContentVersionRef`가 현재 유일한 후속 계약이다. 이는 관측된 콘텐츠 버전을 식별하며, "행사"나 "할인"이라는 별도 타입을 정의하지 않는다. 향후 `PromotionExtractor`는 승인된 추출 단계에서 동일한 참조를 소비할 수 있다. 여기서는 OCR, LLM, 상품·가격·기간·적용 매장의 추정을 수행하지 않는다. URL은 여전히 후보 정보이며, 결제 정보나 개인정보를 새 필드로 도입하지 않는다.

If real persistence is desired, a new `content_versions`/`source_checkpoints` migration would be a separate approved task; this ticket creates no schema or ORM changes. The existing `source_contents`/`content_versions` logical names in `DATA_MODEL` remain a design target, not a claim of implementation.

## PART D — Integration and verification

```text
StoreDiscovery candidate
  -> StoreStorage (rights gate; transaction)
  -> find_stores_within (SERVICE_DISPLAY gate)
  -> build_source_discovery_input
  -> SourceDiscovery (synthetic provider)
  -> SourceMonitor gate with a REVIEW_REQUIRED candidate (RESTRICTED, no fetch)
  -> 명시적으로 검증된 VERIFIED/ALLOWED source -> 합성 monitor -> content hash + extraction reference
```

- Full engine suites are DB-independent; the live tiers use a real PostgreSQL only when `DATABASE_URL` is set.
- `app/discovery/source_monitor.py` has no transport; all monitor tests use `SyntheticContentSource`.
- The acceptance test `test_storestorage_to_source_discovery_to_monitoring_gate` creates a synthetic store with a policy, reads it back, runs SourceDiscovery, verifies the monitor refuses an unverified candidate, then verifies the same URL can be monitored only after the explicit officiality/permission gate is satisfied.
- The test rolls back all writes; no production source or external call is used.

## Verification summary (this ticket)

- Full DB-free suite after the change: `402 passed, 29 skipped` (no failures).
- Full live suite (real PostgreSQL): `429 passed, 2 skipped` (0 failures; includes the same DB-free tests and the live tiers).
- Related live PostgreSQL integration: `test_store_storage.py` `42 passed`; `test_source_pipeline_integration.py` `1 passed`.
- `ruff check` targeted changed files: clean.
- No Alembic migration was created or applied. No DB write occurred in the monitor; no schema was changed.

## Budget

The existing ledger was used at `used=29` at the start and end of this ticket. No SEMAS call was made for reporting, contract work, or SourceMonitor. `used` was not reset or rewritten. Remaining at this point is 71; all new calls still require an explicit budget decision.

## Limitations and open decisions

- `OPEN-005` remains open.
- Only synthetic content was fetched; no actual official page was crawled.
- `SourceCandidate.channel_hint` is a hint, not a channel classification.
- `SourceMonitor` does not persist checkpoints or content; a future DB model must add `content_versions`/checkpoint storage via an approved migration.
- `SourceMonitor` does not perform OCR/LLM extraction or price/period validation; that is the scope of the next engine.
- `I2`/`I21201`/`I20501` classification is the only mapping used; boundary categories (e.g., dessert shops, mixed food/bakery) remain an open product decision.

## GitHub state

- Verification was committed on `develop` (one commit per PART). No PR, main branch, or remote merge.
- The current branch was left clean at the final commit; the remote `origin/develop` was synchronized with the same commit before final reporting.

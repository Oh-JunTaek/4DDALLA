# LONG-RUN-06 — 행사 판정·공개 기록의 영속화 설계 (미적용)

- 기준: `Docs/DATA_MODEL.md` v1.0.0 및 `Docs/LONG-RUN-05-content-evidence-persistence.md`
- 성격: **설계 문서**. Alembic revision, DDL, ORM 변경을 포함하지 않는다.
- 현재 상태: 기존 Alembic head는 `005`이며, 이 문서는 006 이후의 제안 순서를 제시한다.

## 1. 목표와 경계

LONG-RUN-06은 `StorePromotionMatcher`와 `PublicationService`를 실행 가능한 판정 계약으로 구현했다. 이 판정은 입력에 명시적인 콘텐츠 버전과 사건 revision을 요구하고, 판정 결과는 현재 store/event revision의 조합에 종속된다. 그러나 다음 데이터 교환을 아직 실제 테이블에 저장하지 않는다.

- `PublicationService`의 공개/기록 결정과 그 이유
- 지점별 수동 판정의 전체 이력
- 재검증/재개봉 상태의 시간 이력
- 발행/철회 이벤트의 순서와 공개 projection의 불변 스냅샷

따라서 아래 필드는 계약이며, 실제 Alembic/테이블은 아직 없고 향후 설계·승인 대상이다. 본 문서의 내용을 "이미 저장된다"는 의미로 해석하면 안 된다.

## 2. 관계와 권한의 분리

`promotions`는 이미 브랜드 소속 논리적 행사의 중심이다. LONG-RUN-06은 다음을 추가해야 한다.

- `promotion_revisions` — `promotion_id`별 순차 revision. 원본 후보 ID와 해시, 검증 시점, 검증자/규칙 버전을 함께 보존한다.
- `validation_results` (또는 `validation_runs`) — 판정 코드와 상태, 적용된 규칙 버전, 대상 콘텐츠 버전을 별도로 보관한다. 교체된 검증 결과를 덮어쓰지 않고 재검증 이력을 남긴다.
- `promotion_store_rules` — 지점별 포함/제외 결정을 현재/과거 행으로 분리한다. (기존 `store_promotions`는 current 판정으로 유지)
- `publication_records` — 판정 시점, 공개/보류 사유, projection JSON/버전, 갱신 시각을 보존한다.

`promotion_evidence`와 `promotion_items/rules`는 이미 DATA_MODEL §4에 있으므로, VIEW/새 테이블을 만들지 않고 참조만 확장한다. `ContentEvidence`를 `publication_records`에 직접 삽입하지 않고 `content_version_id`로 참조한다.

## 3. 시간대와 유효성

- 모든 시각은 `TIMESTAMPTZ`로 저장하고 어떤 시각을 기준으로 비교했는지 산출 가능한 컬럼을 남긴다. `PublicationService`의 `now`는 요청/평가 시점이며, 이는 `promoted_at`/`published_at`이 아니다.
- 공개 기간(`start_at`, `end_at`)과 `publication_record`의 생성 시각은 별개다. 행사 기간과 "마지막 확인/재검증 시각"의 유효기간을 하나의 컬럼으로 합치지 않는다.
- `period_unknown_approved`와 같은 관리자 판단은 `approval` 이력으로 남기고, 갱신 일자를 함께 저장해야 한다. 기간 없음 자체를 영구적인 것으로 간주하지 않는다.
- `store_promotions`의 유일성(`(store_id, promotion_id)`)은 현재 판정/캐시에 사용되지만, 과거 판정을 보존하려면 별도 이력 테이블을 둔다. 현재 판정을 덮어쓰면서 이전 판정까지 지우지 않는다.

## 4. 목록/공개 상태의 파생 규칙

`PublicationResult.bucket`은 최종 후보 중 하나이며, `publication_records`에는 다음을 저장하는 것을 권고한다.

- `bucket` (`CONFIRMED_LIST`, `UNCERTAIN_LIST`, `UPCOMING_LIST`, `HIDDEN`)
- `reasons`(JSONB 또는 단일 코드 컬럼과 상세 사유의 분리)
- 판정에 사용된 `applicability_revision` 및 `validation_revision`
- `projection_hash`와 projection의 공개용 스냅샷
- `displayable` / `not_displayable`과 만료 시각

confirmed_list projection은 최신 앱 API payload와 분리될 수 있으므로, 불필요한 내부 필드가 외부로 새어 나가지 않도록 publication_records에도 공개가 허용된 값만 보관한다.

## 5. Alembic 변경 순서 제안과 실제 revision

아래 순서는 설계 시점의 제안이며, 실제 구현에서는 의존성을 확인한 뒤 두 개의 추가형 revision으로 나뉘었다(2026-12-02). 006은 content·extraction·queue, 007은 promotion/publication이다. `001`–`005`는 수정하지 않았다.

현재 `001`–`005` 이후를 한 번에 "006"으로 합치지 말고, 롤백/재적용의 검증 비용을 줄이도록 별도의 두 단계로 나누는 편이 안전하다. 아래는 설계 제안이며, 아직 디렉터리/파일 생성 단계도 아니다.

1. **006 — 권한 및 원천 이력**
   - `source_evidence` (출처의 근거 유형·참조·검증 시각)
   - `extraction_runs` (model/version, content version, fingerprint, status)
   - `validation_results` (결과 코드, 규칙 버전, 콘텐츠 버전 참조)
   - 필요 시 `promotion_evidence`와 `promotion_items/rules`는 이미 논리 모델에 명시된 컬럼 추가.

2. **007 — 행사와 공개**
   - `promotions`, `promotion_revisions`, `promotion_scopes`, `promotion_store_rules`
   - `publication_records`
   - `store_promotions`의 현재 판정 캐시와 근거

이 순서는 FK 의존성과 `publication`이 `promotion_revision`과 `store`를 참조할 수 있는 순서를 보장한다. 실제 revision은 두 단계로 나누더라도 분리 적용이 가능하도록 각각 다운그레이드를 독립적으로 만들 수 있어야 한다. 모든 신규 컬럼은 nullable/additive로 시작하고, 백필과 CHECK 제약의 추가는 별도 승인 단계를 거치는 것이 안전하다.

## 6. 검증·배포 전의 명시적 경계

실제 저장 전에는 다음을 데이터로 검증해야 한다.

- 동일 콘텐츠의 반복 수집·재처리에서 `promotion_revisions`가 새로 생기지 않고, 모델 버전이 바뀌는 경우에만 새 검토 기록이 생긴다.
- `store_promotions`의 현재 판정은 이전 이력을 덮어쓰되, `publication_records`에는 이전의 공개 결정이 남아야 한다.
- `PublicationService`의 HIDDEN/UNCERTAIN 전환이 기존 projection 캐시를 즉시 무효화해야 한다.
- `promotion_revisions`의 `status`는 `VALIDATED`/`REVIEW_REQUIRED`만으로 표현하지 않는다. 시점과 당시의 판정을 보존할 수 있도록 `validated_at`과 `validation_status`를 별도 컬럼으로 두는 편이 이력성을 잃지 않는다.

이 설계의 구현은 별도 승인 트랙이었으며, 2026-12-02에 006·007 추가형 revision으로 실제 테이블에 놓였다. 다만 `promotion_items`·`promotion_rules`·`promotion_scopes`·`promotion_store_rules`·`promotion_evidence`·`validation_results`와 이벤트별 N:M 연결의 row 물질화는 후속 범위이고, 현 쓰기 경로는 revision 요약·`store_promotions`·`publication_records`에 집중한다.

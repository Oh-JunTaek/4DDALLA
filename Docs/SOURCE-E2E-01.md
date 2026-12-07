# SOURCE-E2E-01 — PostgreSQL acceptance for the source collection entry path

- Status: completed (2026-12-07). No migration, no production behaviour change beyond the HTTPS boundary hardening recorded below, and no live upstream request.
- Base branch: `develop` at `adfddad863ab8aa3eaf7dcc5ad16047f0681a87a` (SOURCE-LIVE-01 head at the start of this ticket).
- Base Alembic revision: `009` (`009_source_access_and_checkpoint_assets`).
- Related: `Docs/SOURCE-LIVE-01.md`, `Docs/SOURCE-POC-02-PREP.md`, `Docs/DATA_MODEL.md`.

## Purpose

SOURCE-LIVE-01 added the operator-facing live collection boundary; its command-level tests were network-free. SOURCE-E2E-01 supplies the missing PostgreSQL-backed acceptance for the local source-collection entry point (`collect_once`) and confirms the surrounding gates against a real PostGIS database. It exercises the composition that the unit tests deliberately stubbed: source registration → review/purpose grant → dry-run → job claim → collection worker → immutable content version → `promotion.extract` handoff, plus the negative paths for permission denial, failed refresh, and unsupported response format.

The acceptance database is a separate, disposable database. It is never the development database and never mutates the development schema or data. No production source, family website, or external API was contacted.

## Acceptance database

- Server: the existing local Docker PostgreSQL 17 container `4ddalla-db` (`postgis/postgis:17-3.7`), listening only on `127.0.0.1:5432`.
- Test database: `ddalla_e2e_test`, created as a template-backed clone of `template_postgis` (`CREATE DATABASE ... TEMPLATE template_postgis`). A fresh empty database does not inherit the `postgis` extension, so the template clone was chosen intentionally; `PostGIS_Full_Version()` succeeds in the test database.
- Schema: Alembic `upgrade head` executed against the test database only. Result: `alembic_version = 009`; `source_contents`, `content_versions`, `content_blocks`, `content_assets`, `content_access_events`, `source_checkpoints`, `collection_jobs`, `collection_attempts`, `extraction_runs`, `extraction_candidates`, and `source_access_grants` are present.
- Isolation evidence: the development database `4ddalla` stayed at the same revision (`009`) with the same public table set. At the start of this ticket the database catalog differed by the test database only; no migration was applied to `4ddalla`, and no application data was committed (the acceptance tests ran inside a session whose `session.rollback()` removed all seeded rows).
- Scratch cleanup: two abandoned scratch databases created while discovering the template behaviour (`4ddalla_source_e2e`, `4ddalla_source_e2e_with_postgis`) were dropped before reporting. The acceptance database `ddalla_e2e_test` was left in place at revision 009 for reproducibility; dropping it (`DROP DATABASE ddalla_e2e_test`) is safe when no connection is open.

## Acceptance scenarios

Seven DB-backed tests were executed with `DATABASE_URL` pointed at the test database. Each test opens a fresh engine and session, seeds synthetic brands/sources, and rolls back; no test writes to the development database.

| # | Test | Expected, asserted |
|---|------|--------------------|
| 1 | `test_register_review_dry_run_and_collect` | Registration yields `REVIEW_REQUIRED` / `UNKNOWN`; dry-run is not allowed; review with `verified=True`, `collection_permission="ALLOWED"`, and `COLLECTION`/`STORAGE`/`PROCESSING` flips both; one source listed; a synthetic HTML collection returns `SUCCESS`, a `version_id`, and an `extraction_job_id`. |
| 2 | `test_collect_once_claims_only_the_source_monitor_job` | An unrelated pending synthetic job is still `PENDING`; the collected job id differs from it; collection succeeds and produces version + extraction job. |
| 3 | `test_purpose_permissions_are_independent_and_explicit` | `COLLECTION` and `STORAGE` decisions are independent of `EXTERNAL_AI_TRANSFER`; `PROCESSING` is not inferred; revoking `STORAGE` later leaves `inspect_source` with only `storage_purpose_missing` while `COLLECTION` remains granted. |
| 4 | `test_missing_explicit_purposes_do_not_change_existing_state` | A review with no purpose decisions records none; `resolve_source_purposes` is all-False (default-deny); `inspect_source` returns both `collection_purpose_missing` and `storage_purpose_missing`. |
| 5 | `test_collection_is_blocked_when_the_storage_purpose_is_missing` | Review with only `COLLECTION` makes `collect_once` raise `PocError("source is not ready …")`; no `ContentVersion` and no `CollectionJob` row is created (refusal happens before claim/persist). |
| 6 | `test_failed_refetch_preserves_the_existing_content_version` | First round succeeds and writes version 1; a second round (distinct execution key) with a failing fetcher returns `FAILED` / `transport.unavailable`; version count stays 1 with the same `content_hash` and block text; the new job is `FAILED` with `last_error_code="transport.unavailable"`; no extraction job is queued. |
| 7 | `test_unsupported_response_format_creates_no_version` | A synthetic `application/pdf` response is rejected by the monitor (`monitor.content_type`), `collect_once` returns `FAILED`, no `ContentVersion`/`SourceContent` is created, and the job is `FAILED` with `last_error_code = "collection.monitor_failed"`; no extraction job is enqueued. |

Additional boundary checks came from the existing suites without new production code:

- `tests/test_source_monitor.py::test_content_size_and_type_fail_closed` already asserts that a binary payload (`image/png`) fails closed with `monitor.content_type`; scenario 7 confirms the same gate through the full `collect_once` path.
- `tests/test_live_source.py::test_live_collection_requires_tls_before_any_fetcher` (new) confirms `collect_approved_live_source` refuses a registered `http://` URL with `LiveCollectionError` **before** the fetcher factory is called. The lower-level transport still accepts port 80; `tests/test_http_transport.py` continues to use a loopback HTTP server, so the test path was not removed.

## Boundary hardening

The only production change in this ticket is one guard in `app/discovery/live_source.py`: after inspection passes the readiness gate and before the budget/fetcher is created, `collect_approved_live_source` rejects any non-`https` source URL:

```python
if urlsplit(source.url).scheme.casefold() != "https":
    raise LiveCollectionError(
        "live collection requires an https:// registered source URL"
    )
```

Rationale: the live path is an outbound fetch of third-party content; the previous contract allowed `http` on port 80 for the reusable transport (and its loopback tests). Requiring TLS at the operator boundary narrows the data-exposure surface without removing the transport capability. This is a deliberate tighten, not a silent exception: `build_http_fetcher` and the HTTP transport behavior are unchanged, so existing network tests and synthetic collectors keep working.

This boundary does not replace the existing checks in `inspect_source` (officiality, collection permission, URL safety, purpose resolution) or in `SourceMonitor` (method, content type, size, redirect destination).

## Verification commands and results

All commands ran in `C:\Users\wns53\Documents\GitHub\4DDALLA` with the repository virtual environment. Credentials were read from `docker/.env` only inside the test runner; values were never printed or committed.

| Command | Result |
|---------|--------|
| `python -m pytest tests/test_source_poc.py -v` (with `DATABASE_URL` → test DB) | `7 passed` (4 pre-existing DB-gated tests + 3 new acceptance tests) |
| `python -m pytest tests/test_live_source.py tests/test_source_poc_cli.py tests/test_http_transport.py tests/test_http_budget.py -q` | `38 passed` (37 before + 1 new HTTPS test) |
| `python -m pytest -q` (no `DATABASE_URL`, DB-free default) | `565 passed, 45 skipped, 1 warning` in 36.5 s; warning is the pre-existing Starlette/HTTPX deprecation, not a failure |
| GitHub Actions `ci` workflow (push to `develop`, run `47812466408`) | `completed` / `success` on commit `20a0206d5d391d8e08016b78319fde81d6b7f05c` |
| `python -m ruff check .` | `All checks passed!` |
| `python -m py_compile` on changed files | OK |
| `git diff --check` | clean (no whitespace errors) |

The database suite was run against `ddalla_e2e_test` at revision 009; the same seven tests satisfy the pre-existing `skipif(not DATABASE_URL)` marker, so a database-free CI run skips them by design and does not count them as passing.

## Security and data rights

- No real Gong Cha, Hollys, or KFC URL was requested; no external DNS resolution or HTTP request was made by the acceptance tests. The only server traffic was the loopback fixture already used by `tests/test_http_transport.py`.
- No OCR, LLM, SEMAS, or promotion-extraction model was invoked.
- Synthetic content only ("Synthetic Latte", synthetic brand names); no personal data or secrets were written.
- The acceptance database lived in the local disposable Docker volume; no production data was touched. The development database was compared read-only and its revision/table snapshot was unchanged.
- The auxiliary scratch databases created while discovering the template behaviour were dropped; the acceptance database remains at revision 009.
- The new HTTPS guard does not add logging of URLs or credentials; `LiveCollectionError` messages carry no secret material.

## Known limitations

- The acceptance run validates the local orchestration path with a synthetic fetcher; it does not validate a real third-party page body, ROAS, crawl policy, or content-provider terms. Those remain out of scope and require separate approval.
- `test_live_source.py` and `test_http_transport.py` continue to exercise the loopback HTTP transport; the HTTPS rule applies only to the operator live path.
- The `source_contents` unique constraint is still not URL-unique when `external_content_id` is NULL; acceptance does not add such a constraint.
- The DB tier remains `skipif(not DATABASE_URL)` deliberately; a CI job without a disposable PostgreSQL URL skips these tests rather than implying they passed.

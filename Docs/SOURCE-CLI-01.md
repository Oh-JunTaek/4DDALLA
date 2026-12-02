# SOURCE-CLI-01 — Official-source registration and local dry-run CLI

- Branch/source: `develop`
- Scope: provide a local operator-facing CLI that registers and reviews official sources, inspects permission state, and prepares collection items; real network collection remains disabled.
- This document records the implemented command surface and the test evidence.

## 1. Commands

The CLI module is `app.discovery.source_poc_cli`. It is invoked as `python -m app.discovery.source_poc_cli`; the implementation resolves `DATABASE_URL` through the existing schema rather than logging or copying it.

```text
python -m app.discovery.source_poc_cli register \
  --url https://example.com/events --channel-type official_homepage \
  --brand-id <UUID> --evidence-ref manual-observation

python -m app.discovery.source_poc_cli review \
  --source-id <UUID> --verified \
  --collection ALLOWED \
  --purpose A --purpose B --evidence-ref manual-review

python -m app.discovery.source_poc_cli list [--brand-id UUID] [--store-id UUID]

python -m app.discovery.source_poc_cli inspect --source-id UUID

python -m app.discovery.source_poc_cli dry-run \
  --source-id UUID --request-budget 1 --execution-key nightly-2026-12-03
```

`collect-once` remains intentionally not wired to any fetcher in this revision. It exits non-zero, because an actual collection path must be supplied explicitly by the caller; the CLI never sends HTTP on its own.

## 2. State transitions

- `register` creates a candidate source and attaches it to exactly one existing brand or store. It records the candidate as `REVIEW_REQUIRED` with `UNKNOWN` collection permission.
- `review` changes the state to `VERIFIED` and `ALLOWED` only when the operator passes the corresponding flags. It appends evidence rows and purpose decisions; it does not “auto-approve” from URL appearance.
- `list` and `inspect` are read-only. The output names the current identity status, collection permission, and any missing purposes.
- `dry-run` is read-only. It evaluates identity, URL safety, allowed method, request budget, and the required `COLLECTION`/`STORAGE` purposes without writing to `collection_jobs` or `source_access_grants`.

## 3. Integration test

A live-PostgreSQL test (`tests/test_source_poc.py`) verifies the intended positive path:

1. register a synthetic source;
2. review the source to `VERIFIED` + `ALLOWED`;
3. inspect and dry-run it;
4. collect a controlled HTML fixture through the existing `process_collection_job`;
5. assert that a `ContentVersion`, `SourceCheckpoint`, and `promotion.extract` job are created.

The same test also asserts that `DRESTRICTED` permission results in `dry-run` failure. The test is skipped when `DATABASE_URL` is not set; existing DB-free test runs do not exercise network or PostgreSQL.

## 4. Validation run

- New integration test: passed against the local PostgreSQL instance.
- DB-free suite: run separately; no regression observed.
- New test file remains gated by the existing `DATABASE_URL` convention.
- Ruff and format checks were run on the new modules.

## 5. Remaining limitation

The CLI adds the source registration/review/inspection/dry-run surface but does not perform an actual HTTP fetch. The `collect-once` path is still only implemented as a library function (`collect_once`) with an injected fetcher; it is not automatically reachable from the command line in this revision. This is intentional: an actual collection command requires an explicit safety review against the source-approval scope and must not perform network I/O through an implicit default.

## 6. Operator decision needed

Before enabling any actual `collect-once` outside tests:

1. confirm a concrete allow-listed source/file.
2. approve the fetch mechanism (SSR/API/RSS/HTML) and the per-run budget.
3. confirm that `review` has been performed for the exact domain.
4. record the operation in the audit log if applicable.

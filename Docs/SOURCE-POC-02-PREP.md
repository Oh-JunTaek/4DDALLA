# SOURCE-POC-02-PREP — Brand event-source candidate readiness and Gong Cha execution plan

- Status: prepared (2026-12-06). No source was registered, no database was written, and no external HTTP/DNS request, OCR, or LLM call was made.
- Base commit: `f88815b` on `develop`.
- Related contracts: `Docs/SOURCE-CLI-02.md`, `Docs/SOURCE-CLI-01.md`, `Docs/ENGINE_SPEC.md` §4–5, `Docs/DATA_MODEL.md` §3, `Docs/ARCHITECTURE.md` §6.

## 1. Purpose and authorization boundary

Three candidate Korean brand event channels are in scope for the source POC:

- Gong Cha — `https://www.gong-cha.co.kr/brand/content/eventlist`
- Hollys — `https://www.hollys.co.kr/news/event/list.do`
- KFC — `https://www.kfckorea.com/promotion/promotionlist/A801`

They are candidates for a source link and an approval workflow. Recognition of a brand-specific host or a likely event path is not evidence of officiality. This document does not grant collection, storage, processing, commercial-use, or redistribution rights for any of them. Those decisions remain explicit operator decisions recorded through the existing review/evidence boundary.

This preparation step is also not an approval of the candidate pages as valid event catalogs. No page content, robots policy, terms of service, pagination behavior, or response structure was inspected. The only URL check performed was one read of the implementation's pure URL-safety function; that does not resolve DNS, follow redirects, or verify who controls the domain.

## 2. Existing boundary reused

No new module, table, request method, or fetcher is introduced by this preparation. The existing components already provide the required guards:

- `register_official_source` accepts exactly one brand or store link, screens the URL statically, and creates the source with `SourceIdentityStatus.REVIEW_REQUIRED` and `CollectionPermissionStatus.UNKNOWN`. Registration is therefore a candidate record, not an officiality verdict.
- `review_official_source` records an operator's explicit identity and permission decision and appends a `SourceEvidence` row. It does not infer officiality from URL appearance, and it does not infer one purpose decision from another.
- `grant_source_purpose` appends an explicit allow/deny decision per purpose. The latest decision wins; an absent decision denies. A separate `PROCESSING`, `STORAGE`, `SERVICE_DISPLAY`, or `EXTERNAL_AI_TRANSFER` decision is never implied by collection permission.
- `inspect_source` and `dry_run` are read-only. They re-evaluate the current database state and check both `COLLECTION` and `STORAGE`; `dry_run` creates a plan and execution key but does not create a collection job.
- `collect_once` claims one explicit monitor job, not an unrelated pending job. The injected fetcher is the only network boundary. A successful round creates/updates immutable content and an extraction job; it does not itself validate a promotion or publish it.
- `SourceMonitor` normalizes HTML, strips scripts/styles and comments, and hashes visible text and assets. A changed document is `NEW`/`UPDATED`; an unchanged document is `UNCHANGED`; a transport failure is `FAILED` and is never reclassified as an ended event.

The stock CLI exposes `register`, `review`, `list`, `inspect`, `dry-run`, and `collect-once`. Its `collect-once` mode accepts `--synthetic-fetcher` for local tests; without that flag it deliberately refuses because there is no implicit network path. The concrete `HttpContentFetcher` exists, but the CLI does not wire it to a live source. A live attempt therefore requires a separate, explicitly approved caller that supplies that fetcher; this preparation document does not make that wiring or approval.

## 3. Candidate sources

All three URLs passed `url_safety_issue` with a `None` result in this workspace. That is a static scheme/host/credential check only; it is not a DNS, ownership, availability, or terms check.

| Brand | Candidate channel | Candidate URL | Method | Static screen | Status |
|---|---|---|---|---|---|
| Gong Cha | Event list (candidate) | `https://www.gong-cha.co.kr/brand/content/eventlist` | `HTML` | passed | First candidate for a controlled live attempt; not approved |
| Hollys | News/event list (candidate) | `https://www.hollys.co.kr/news/event/list.do` | `HTML` | passed | Candidate only; not inspected or approved |
| KFC | Promotion list (candidate) | `https://www.kfckorea.com/promotion/promotionlist/A801` | `HTML` | passed | Candidate only; not inspected or approved |

The paths normalize differently (`/brand/content/eventlist`, `.do`, and a numbered promotion page), so a single parser assumption would be unsafe. Each source should receive its own parser/extraction contract and its own review evidence once a page is actually inspected. The numeric-looking sections and page identifiers in those URLs are inputs to discover, not conclusions about freshness, region, or store scope.

`channel_type` is a free-text taxonomy in the physical model; a label such as `official_event_list` is descriptive only. It is not a permission, an officiality signal, or a score of trust. The candidate table above should not be read as a mapping of brands to approved channels.

## 4. Readiness findings

| Gate | Status | Consequence |
|---|---|---|
| Static URL safety | Passed for the three literal URLs | The URL layer is not blocking; this is not a legal or officiality conclusion |
| Domain ownership / official channel | Not verified | Registration would remain `REVIEW_REQUIRED`; do not approve on the URL alone |
| Terms and data-use rights | Not reviewed | No storage, reuse, redistribution, or external AI transfer may be assumed |
| Internal brand/store UUID | Not supplied in this ticket | `register` cannot be run correctly until an existing brand or store UUID is selected; do not invent one |
| HTML/API shape | Not inspected | No parser, schema, or pagination strategy can be frozen yet |
| Live fetcher authorization | Not granted | `collect-once` cannot make a real request from the stock CLI; the synthetic mode is not a substitute |
| Collection limits | Not yet instantiated | The per-request defaults do not implement the 20-request round cap; see below |

Two further constraints matter for interpretation, not for code selection:

1. A source can be `VERIFIED` and `ALLOWED` while storage remains denied. The worker would block with a storage-permission reason and create no `ContentVersion`; the source would remain reviewed, not published as an offer.
2. A one-time network failure is not a signal that the event ended. The existing state machine deliberately maps failures to `FAILED` and keeps `MISSING_FROM_LIST`/`UNAVAILABLE` separate.

## 5. Gong Cha execution plan

Gong Cha is the first live candidate because the request calls for a controlled first collection. Selection is a planning order only; it is not an officiality or rights approval. The sequence below should be executed only after the operator supplies the missing evidence.

### 5.1 Preconditions

1. Select the exact brand UUID (or store UUID) that the source should link to:
   the existing registry forbids linking a source to both or to neither.
2. Record the operator's officiality decision for the URL. No officiality review has been completed; this step is the point at which that decision must be made and evidenced.
3. Record the data-use rights separately. At minimum, `COLLECTION` and `STORAGE` must be explicitly allowed for the intended storage path. `PROCESSING` is not implied; if extraction is promised later, it needs its own decision, not an assumed permission.
4. Approve a concrete fetcher and the request budget. The stock `collect-once` command cannot supply a real fetcher; a separate adapter/invocation is required.

### 5.2 Register and review

Once those preconditions are met, the form the existing CLI expects is:

```text
python -m app.discovery.source_poc_cli register \
  --url https://www.gong-cha.co.kr/brand/content/eventlist \
  --channel-type official_event_list \
  --method HTML \
  --brand-id <existing-brand-uuid> \
  --evidence-ref "operator-reviewed-official-channel"
```

The expected result is `REVIEW_REQUIRED` plus `UNKNOWN`, not `ALLOWED`. If the operator has separately confirmed officiality and the applicable data-use rights, the review step records those decisions explicitly:

```text
python -m app.discovery.source_poc_cli review \
  --source-id <UUID> \
  --verified \
  --collection ALLOWED \
  --allow-purpose COLLECTION \
  --allow-purpose STORAGE \
  --evidence-ref "operator-review-2026-12-06" \
  --decided-by "<operator>"
```

Those flags are necessary but not sufficient: `PROCESSING` remains denied unless separately allowed, and this command does not validate the page's contents. The review path is an audit statement; it is not a legal conclusion. `robots.txt` or a similar file, even if inspected later, would not by itself establish a right to store or reuse content.

### 5.3 Inspect and dry-run

Before any network call:

```text
python -m app.discovery.source_poc_cli inspect --source-id <UUID> --request-budget 1
python -m app.discovery.source_poc_cli dry-run --source-id <UUID>
```

Both are offline. `inspect` is read-only and returns exit code 2 while required prerequisites are missing. `dry-run` additionally tests the exact source state, method, URL safety, a positive request budget, `COLLECTION`, and `STORAGE`; no monitor job is created. A successful dry-run is the gate for allowing a live attempt; it must not be skipped because the source was recently registered.

The `--request-budget` value is the maximum number of HTTP attempts within one fetch (the initial request plus redirects). It is not a process-wide quota. The default of 1 permits no redirect; if the site's canonical URL redirects, the fetch must be given a budget that covers that chain. This is a separate control from the planned 20-request aggregate.

### 5.4 Live fetch and the 20/1/1 MiB envelope

The stock `collect-once` command cannot execute this step: without `--synthetic-fetcher` it returns a structured error and exit code 2, and `--synthetic-fetcher` is an explicitly non-network test mode. A live attempt therefore requires a separate caller/adapter that passes an approved `HttpContentFetcher` into `collect_once` (or otherwise invokes the same `process_collection_job` boundary). That wiring is not part of this preparation and is not authorized by the existence of the URL.

The deployment controls are:

- **Request count:** `HttpBudget(total_calls=20, max_calls_per_second=1.0, max_concurrent=1)`. The generic `POC_BUDGET_PARAMS` defaults in `http_budget.py` (100 total calls) are not the ticket's limit and must not be reused unchanged.
- **Concurrency:** one budget reservation at a time; `max_concurrent=1` is serialized by the budget. The worker also invokes fetches sequentially, but both facts should be preserved in the adapter.
- **Wire size:** `collect_once(..., max_content_bytes=1_000_000)` sets the per-fetch `ContentFetchRequest.max_bytes`; the default is already 1,000,000, so the cap should be made explicit rather than assumed.
- **Decompressed size:** `HttpContentFetcher` defaults `max_decompressed_bytes` to 5,000,000. A stricter 1 MiB ceiling requires constructing it with `max_decompressed_bytes=1_000_000`; otherwise gzip expansion could exceed the ticket's payload limit despite the compressed-body check.
- **Redirects:** `max_redirects=3`; each redirect consumes from the same per-fetch `request_budget` and is re-evaluated by the transport's URL/host checks. A redirect chain is therefore not free, and a redirect to another host is not silently accepted.
- **Allow-list:** the exact host `www.gong-cha.co.kr` and port `443`; the transport does not treat a parent domain or every subdomain as consented. DNS answers are checked at connection time so an internal address cannot be substituted.
- **Retries:** the transport marks `429` and 5xx failures as retryable, but no retry loop is present or part of this plan. Any retry would be a personal approved decision and must be counted against the same 20-request budget; the safe default is no retry, record the failure, and stop.

The 20 requests must remain an aggregate for the approved round. The existing `request_budget` field is not a substitute for that aggregate: as noted in the model, it bounds one fetch's initial request plus redirects. A wrapper that reserves once per top-level fetch enforces the aggregate only at fetch granularity; if redirects must also be counted individually against the 20, the wrapper needs a per-hop reservation as well. That difference should be settled before the live run, not inferred after the fact.

### 5.5 Collection and post-collection boundary

With the adapter approved, the same `collect_once` function is called with `source_id`, `worker_id`, `request_budget`, `execution_key`, the approved fetcher, and `max_content_bytes=1_000_000`. The job remains bound to the explicit source-monitor job; an unrelated pending job cannot be claimed. The `execution_key` should identify this round (for example, a date or operator invocation), making a repeated round idempotent without silently reusing an accidental one.

On success, the worker persists the content version and enqueues a `promotion.extract` job when storage is allowed. The source step does not run OCR or LLM inference and does not publish or approve an offer. A `FAILED` result or a 404/5xx response is a transport or observation failure; it must not be interpreted as the event having ended. A later extraction or review may reject the content; that is separate from the source fetch. Do not rewrite or overwrite an already persisted version as a workaround.

On any blocked or denied result (storage denied, identity not verified, unsupported method, unsafe URL, response too large), the round should stop with a structured failure. Do not bypass the gate by calling the normalizer or parser directly. The safe fallback is to leave the stored state unchanged and record the structured failure; a synthetic content version must not pretend to represent the page.

## 6. Verification performed in this preparation

These checks are limited to the existing code and inputs; none of them reached the candidate websites.

- `url_safety_issue` returned `None` for all three literal URLs. This is a pure static check; it does not resolve DNS, follow redirects, or prove domain ownership.
- `python -m app.discovery.source_poc_cli --help` listed the six command families: `register`, `review`, `list`, `inspect`, `dry-run`, and `collect-once`. `collect-once --help` showed only `--synthetic-fetcher` as an opt-in fetcher; there is no live-network flag.
- `tests/test_source_poc_cli.py`: `3 passed` in the DB-free CLI test suite.
- `tests/test_source_poc.py`: `4 skipped` because `DATABASE_URL` is not set. These integration tests are not proof of DB behavior in this run and were not counted as passing.
- Related DB-free suites: `tests/test_source_registry.py` + `tests/test_http_budget.py` → `13 passed, 1 skipped`; `tests/test_source_monitor.py` + `tests/test_http_transport.py` → `24 passed`; `tests/test_source_discovery.py` → `50 passed`. The transport suite uses a loopback test server; it did not contact a brand endpoint.

No full-suite, migration, or live-network verification was run. The public acceptance test for a real Gong Cha page has not happened yet; any claim that the page is currently available, parseable, or correctly licensed would be unsupported.

## 7. Remaining limitations and decisions needed

1. **Officiality:** no evidence in this document establishes that any of the three hosts is an officially controlled brand channel. The URL shape is not enough.
2. **Rights:** no terms, robots policy, copyright statement, or storage/redistribution permission was reviewed. Nothing in this document should be read as a rights grant.
3. **Identity:** the internal brand/store UUID for Gong Cha is not supplied. Registration cannot be completed without one; and change to `stores.brand_id` is neither required nor authorized here.
4. **Page contract:** the response format, pagination, and canonical event identifiers are unknown. A single parser plan across Gong Cha, Hollys, and KFC would be speculative; each source needs its own inspected contract.
5. **Live adapter:** no approved live fetcher is wired to the CLI. The stock CLI's synthetic mode proves the queue/persistence path, not access to an external website.
6. **Budget accounting:** the 20-attempt aggregate and the 1 MiB decompression ceiling are caller-side obligations, not attributes of `collect-once` itself. A future caller must not silently use `POC_BUDGET_PARAMS` or transport defaults.
7. **Scope:** this document does not modify `stores.brand_id`, does not register a source, does not alter permissions, and does not create a new schema. Those remain separate approved operations.

The smallest safe next step after the operator supplies the missing UUID/rights decisions is: register the candidate, inspect it, and dry-run it. Only then should a separately approved live adapter be attached; even then, the first Gong Cha run should be a single-source, single-round test with the counters above, not a multi-page crawl.

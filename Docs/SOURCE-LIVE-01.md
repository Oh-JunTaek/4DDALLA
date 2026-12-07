# SOURCE-LIVE-01 — operator-facing live HTTP collection boundary

- Status: implemented (2026-12-06). No real brand source was contacted; all command-level tests use synthetic or loopback executors.
- Base commit: `bf2a359`.

## Purpose

SOURCE-POC-02-PREP prepared review-approved source candidates but deliberately left the live network path disabled. SOURCE-LIVE-01 adds that opt-in step without letting a collection result become a promotion decision or an automatic publication.

The implementation connects the existing `HttpContentFetcher` to `collect_once` through a narrow command-layer boundary. It does not replace `SourceMonitor`, `process_collection_job`, the identity gate, or the existing publication pipeline.

## Implemented boundary

A new module, `app/discovery/live_source.py`, owns the approval and transport setup:

- `collect_approved_live_source` returns a structured error unless `confirmed_live_network=True` is supplied. The CLI surface exposes this as `--confirm-live-network`.
- The source must already have `SourceIdentityStatus.VERIFIED`, `CollectionPermissionStatus.ALLOWED`, `COLLECTION`, and `STORAGE` purpose decisions. `inspect_source` performs that gate; `collect_once` repeats its checks before claiming the job.
- The fetcher host and port are derived from the registered source's canonical URL; the CLI does not let an operator choose an arbitrary host.
- The source URL must pass `url_safety_issue`, must not embed credentials, and must use port 80 or 443; the transport's redirect revalidation prevents a redirect from silently widening that approval. The operator-facing live command additionally requires `https://`; a plain-HTTP URL is refused before any fetcher is built, while the lower-level transport keeps port 80 for the loopback test servers.

- A shared `HttpBudget(total_calls=20, max_calls_per_second=1.0, max_concurrent=1)` is attached to the fetcher. The transport reserves one slot immediately before each HTTP attempt (initial request and every redirect) and releases it after the attempt; an exhausted or unavailable slot returns `transport.request_budget`.
- The fetcher uses `max_bytes=1_000_000` and `max_decompressed_bytes=1_000_000`. `collect_once` also passes `max_content_bytes=1_000_000` so the compressed request cap stays explicit.
- There is no retry loop. Transport status `429` and 5xx responses may be marked retryable, but the live command does not retry them; one failure breaks the run and is recorded as a job failure.
- `collect_once` keeps its existing mutable-content persistence and `promotion.extract` handoff; it never validates a discount, approves an offer, or publishes it.

### CLI surface

```text
python -m app.discovery.source_poc_cli collect-live \
  --source-id <UUID> \
  --worker-id local-operator \
  --request-budget 20 \
  --execution-key 2026-12-06-gongcha-round \
  --confirm-live-network
```

`collect-live` is a separate command. The existing `collect-once` command remains synthetic-only; the synthetic mode still does not touch the network.

The `--request-budget` value is one bounded fetch's initial request plus redirect allowance and is also restricted to 1–20. The shared `HttpBudget` independently applies the same 20-attempt ceiling across the run; one may not be substituted for the other.

## Security properties

- No credentials, login cookies, or proxy material are accepted by the fetcher.
- DNS answers are still checked for loopback/private/link-local/reserved/multicast space before connection; loopback remains test-only in existing transport tests.
- The address chosen after the first DNS answer is pinned for the actual socket connection; this closes the resolver-rebinding window.
- Redirects are capped at three; cross-host or cross-port redirects fail the transport's host/port allow-list.
- The response size checks apply to both the compressed wire body and the decoded payload. `HttpContentFetcher.max_bytes` is now a hard ceiling, so a larger request cannot widen it.
- There is no image request path or image parser in this boundary. `SourceMonitor` only continues to hash normalized text and metadata; it does not fetch linked images or bypass any content-type rule.

## Verification

The implementation was checked with:

- `python -m pytest tests/test_live_source.py tests/test_source_poc_cli.py tests/test_http_transport.py tests/test_http_budget.py -q` → `38 passed`.
- `python -m pytest -q` → `565 passed, 45 skipped` (DB-gated tests not executed; the PostgreSQL-backed acceptance run is recorded in `Docs/SOURCE-E2E-01.md`).
- `python -m ruff check .` → all checks passed.
- `python -m py_compile` on the changed Python files.
- `git diff --check`.
- Manual CLI help checks: `collect-live` is present and requires `--confirm-live-network`.

The test suite covers:

- network-disabled default;
- explicit approval gating before any fetcher construction;
- HTTPS-only refusal of a plain-HTTP source URL before fetcher construction;
- source not ready / missing storage permission prevents the fetch;
- host/port pinning and endpoint limits;
- real HTTP redirection and per-attempt budget accounting using a loopback test server;
- compressed-body and decompressed-body ceilings;
- DNS rebinding/private-address rejection and redirect host rejection in the existing transport tests.

No real Gong Cha, Hollys, or KFC URL was requested. No test creates a source, brand, or review decision. There are no database-write tests in this ticket; database-backed acceptance of the collection boundary is documented separately in `Docs/SOURCE-E2E-01.md`.

## Known limits

- The live command does not create promotion candidates; it only persists an immutable content version and queues the downstream extraction stage.
- The command does not evaluate the source's business terms or update the approval state. A source must still be explicitly reviewed before use.
- Pagination/broad crawling is not implemented. One call makes one bounded fetch; a second page would require another operator-approved invocation and another weighing against the same external limit.
- The host allow-list is exact, not wildcard. A root-domain redirect to a different host fails unless that host is the registered source's own host.
- A single live invocation enforces the 20-attempt ceiling; this ticket does not add a cross-process budget ledger.

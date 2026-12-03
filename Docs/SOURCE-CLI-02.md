# SOURCE-CLI-02 — source review CLI and targeted collection

## Status
Implemented as a local, operator-facing POC boundary. It is not an autonomous
publication path and does not approve an offer for display.

## Purpose
This ticket completed the local source POC command surface started in
SOURCE-CLI-01. The commands let an operator register an official source,
record explicit identity/review decisions, inspect readiness without touching
the network, run the same check without mutating the database, and optionally
execute one already-authorized synthetic collection round through an injected
fetcher.

## Implemented behavior

### Registration
`register` records a candidate source and links it to exactly one internal brand
or store. Registration deliberately starts with:

- `REVIEW_REQUIRED` identity status;
- `UNKNOWN` collection permission.

It does not imply officiality, collection authorization, or any content-use
purpose. Invalid UUIDs and invalid user input raise a user-correctable
`PocError` rather than a raw UUID/value exception.

### Review
`review` first applies the officiality and collection-permission decision, then
records only the purpose decisions supplied by the caller. Every decision is
stored as an append-only `SourceAccessGrant`; a later `allowed=False` row
revokes that purpose by superseding the previous decision, without rewriting
prior history.

The legacy positional `purposes` argument remains available, but it names only
explicitly allowed purposes. It does not imply unrelated purposes. In
particular, collection permission or officiality never automatically grants
storage, processing, internal analysis, service display, external AI transfer,
redistribution, or commercial use.

When `purpose_decisions` is supplied, its map is authoritative and `False`
values are honored. The returned `ReviewedSource` includes both the permitted
purpose names and the granular decision records so callers can see denials as
well as grants.

### Inspection and dry-run
`inspect` and `dry-run` do not fetch the web. They evaluate the source against
the current database state, including identity, collection permission, URL
safety, permitted method, request budget, and the separately resolved
`COLLECTION` and `STORAGE` purpose decisions. A dry-run returns an execution-key
and approval summary; it does not create a monitor job or leave a DB row behind.

### Targeted collection
`collect-once` binds the operation to one explicit monitor job. It creates a
single source-monitor job with an idempotency key derived from the execution
round, then claims only that job ID. The previous queue's "claim any pending
job" behavior is insufficient for this boundary because an unrelated stale job
could otherwise consume the attempt.

The fetcher is the only network boundary. The CLI's synthetic-fetcher mode is
explicitly opt-in; merely supplying a source ID must never turn into a live
website request. The job remains subject to the worker's existing identity,
permission, URL, method, and request-budget checks.

On success, the result reflects the actual stored `ContentVersion` rather than
an assumed status. The returned extraction job ID is resolved from the
`promotion.extract` job whose idempotency key is
`extraction:{version_id}`. On failure, `collect-once` returns the stored job
status and last error code instead of reporting an incomplete round as
successful.

## Safety and scope boundaries

- No arbitrary external site collection is implemented.
- No OCR or LLM inference is performed by this flow.
- No claim is made that a source was approved merely because it registered.
- No status is upgraded from `REVIEW_REQUIRED` or `UNKNOWN` without a recorded
  operator decision.
- The queue's lease/attempt mechanics are reused; no new scheduler or external
  broker was introduced.
- The contract intentionally refuses to accept an unrelated pending job when
  a specific source-monitor job is requested.

## Non-goals and limitations

- This POC does not implement a production review UI.
- It does not validate trademark status or legal rights.
- It does not automatically reconcile provider place records with stores.
- It does not enforce a hard semantic distinction between identity
  verification and content permission; those remain separate fields and are
  evaluated separately by callers.
- The synthetic-fetcher path is for tests and local dry-runs only; it is not a
  substitute for approved provider integration.

## Verification notes

The CLI routing tests exercise argument parsing, purpose-decision parsing,
UUID error handling, DB session commit behavior, and output serialization
without requiring a database. The integration tests under
`tests/test_source_poc.py` are conditionally skipped when `DATABASE_URL` is
absent because collection persistence depends on PostgreSQL availability. These
tests were not counted as passing in a DB-free run.

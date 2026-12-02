# LONG-RUN-05 — Content Evidence and Persistence Design (2026-12-02)

Status: DESIGN ONLY. No Alembic revision, DDL, ORM mapping, or migration was
created or applied for this document. The design is reviewed only against the
logical schema in `Docs/DATA_MODEL.md`; implementation requires separate approval
under `AGENTS.md` §3.

For the publication and release-record extension, see
`Docs/LONG-RUN-06-publication-persistence.md` (design only, not applied).

## 1. Scope

The first extraction implementation (`app/promotion/content.py` and
`app/promotion/extraction.py`) passes an immutable `ContentEvidence` object to
the extractor.  It is a process-local value object, not a database record.
Persisting it raises four questions:

1. which bytes were actually processed;
2. under which permission or policy version they were available;
3. how to avoid re-extraction after a crash or retry;
4. what happens when access is revoked or the retention window ends.

This document proposes answers without changing the logical contract.  The
object hash remains the integrity anchor; the object store (if any) remains
unselected and out of scope.

## 2. Existing logical entities

`Docs/DATA_MODEL.md` already defines:

- `source_contents` — one logical article/media item from a source;
- `content_versions` — immutable, numbered content versions with `content_hash`
  and `asset_hash`;
- `source_checkpoints` — the last monitored list/detail state;
- `content_observations` — observation events;
- `extraction_runs` — extraction/model/version and raw candidate payload;
- `promotion_evidence` — field path to a source block or image region;
- `promotions` / `promotion_items` / `promotion_rules` / `promotion_scopes` —
  the downstream entities.

No new *logical* entity is required to explain the evidence delivered to the
extractor.  The missing pieces are an **access record** and a **run receipt**,
not a second content model.

## 3. Evidence access record

A `ContentEvidence` object bundles `access` with the bytes for convenience.
Persisting that bundle directly would couple article content to an authorization
decision that could be repudiated later.  The proposed split is:

- keep `content_versions` immutable (hash, media types, observation time);
- add a `content_access_events` table (proposed name) referencing
  `content_versions.id`, with (`purpose`, `granted_at`, `revoked_at`,
  `policy_version`, `policy_id`, `information_source`).
- make it append-only; a revocation is a new row, not an update of the
  original grant.

This preserves the key invariant: a hash proves that the bytes have not changed;
the access row proves that the engine was allowed to process them.  An extractor
must read both.  A `ContentAccessGrant` in memory is only a projection of the
latest applicable access rows.

The table must also record `extraction_schema_version` or a comparator that
allows the extractor to distinguish a permitted read under an older schema from
an unauthorized replan.  The minimal form is a nullable `extraction_schema`
column on the access event; no schema-version model is required at this stage.

## 4. Extraction run receipt

`extraction_runs` can serve as the natural idempotency record, but it needs a
deterministic key.  The in-memory
`extraction_idempotency_key()` helper returns exactly the dimensions that must
be persisted for a replay:

```
content_id, content_hash, content_version,
schema_version, extractor_version, model_id, model_version
```

The proposed columns are:

| Column | Rule |
|---|---|
| `input_content_version_id` | FK; not the raw file itself |
| `content_hash` | CHECK: 64 lowercase hexadecimal characters |
| `extractor_version` | MAJOR.MINOR.PATCH validated by the engine |
| `schema_version` | `1.0` in this ticket's supported set |
| `model_id` / `model_version` | opaque provider/model identity |
| `candidate_fingerprint` | SHA-256 of the normalized candidate set |
| `status` | `SUCCESS` / `FAILED` / `UNSETTLED` |
| `started_at`, `finished_at` | TIMESTAMPTZ; crash leaves `finished_at NULL` |
| `error_code` | safe code; never prompt text or provider response |

A unique constraint on
`(input_content_version_id, content_hash, extractor_version, schema_version,
model_id, model_version)` prevents the same work on the byte-identical version.
It does **not** prevent a later run with a different model version; that run is
a new row and must not overwrite the prior candidate set.  The
`candidate_fingerprint` lets an operator see whether the two outputs came from
the same semantic decision.

`UNCHANGED` is not stored as a new run.  A replay with the same key returns the
already completed receipt.  To make that cheap, the engine can store the final
canonical candidate fingerprint next to the receipt; the full candidate payload
already belongs to the candidate tables, not this receipt.

## 5. Candidate and evidence persistence

Extraction output is not promoted to a promotion until validation passes.
This matches `ENGINE_SPEC.md` §6–7 and the invariant that open/extraction stages
are separate from publication.

The `extraction_runs` row can be linked to raw candidate rows through a new
`extraction_candidates` table:

- `run_id`
- `position` (0-based, deterministic)
- `content_hash`
- `candidate_fingerprint`
- `payload` (JSONB, schema-versioned)
- `validation_result` (nullable until a validator receipt exists); or keep
  validation as a separate `validation_runs` row.

The candidate payload is intentionally JSONB: it is the extraction model's
output, not a public API.  It must not contain credentials, prompts, or
unreviewed raw image bytes.  Field-level evidence belongs in
`promotion_evidence` once the candidate is validated; candidate-stage anchors
can be mirrored as `candidate_evidence` (or stored as a JSONB list inside
`extraction_candidates`) until a validator releases them.

`promotion_evidence` must ultimately reference a **stable content block id**.
The current `ContentEvidence` uses an opaque `block_id`; the persistence layer
should assign these nested ids deterministically (for example a hash of the
canonical block plus ordinal) rather than trusting the model's claim.  This is
also the place to enforce bbox/polygon coordinates for image evidence.

## 6. Duplicate and retry behavior

Three distinct idempotency levels are useful for operations:

1. **Key replay** — same tuple and same semantic fingerprint: return the original
   completed receipt; do not call the model.
2. **Same content, new model** — new receipt; emit a new candidate set.  The
   validator may compare fingerprints, but the older candidates remain
   immutable; no upsert.
3. **Same candidate, another run** — candidate identity is not a global UUID
   generated by the model.  The engine assigns a stable candidate revision
   id (or a deterministic hash of content version + normalized payload).  The
   downstream uniqueness rule is on `(run_id, candidate_sequence)` plus a
   natural-key fingerprint; never on model-supplied ids.

The current `PromotionExtractor._build_candidates` collapses byte-identical
drafts within one response.  That is a local safety net, **not** the database
idempotency mechanism.  The persistence layer still needs the unique key above.

## 7. Crash recovery

Crash windows:

- **before** the candidate commit: record `extraction_runs.status='STARTED'`;
  on startup, mark stale rows `ABANDONED`; no partial candidates are promoted.
- **during** candidate insertion: one transaction inserts the run plus all
  candidate rows; a partial transaction is rolled back by the database.
- **after** candidates but before validation: receipts are reusable; validation
  creates its own immutable pass or review record.
- **after** validation but before publication: publication (not in this ticket)
  re-reads the validated revision; it never trusts an in-memory candidate.

This is why the design does not claim a durable "atomic checkpoint" around the
whole extraction.  It is an append-and-transaction model; the global atomic
boundary would require a queue/lease policy that `ENGINE_SPEC.md` leaves to a
future ticket.

## 8. Revocation and retention

- A revoked ACCESS row does not rewrite history.  The bytes already extracted
  may remain in the result, but a new run must not use the same bytes.  The
  extractor's in-memory gate (`identity_status == VERIFIED`,
  `collection_permission == ALLOWED`, `PROCESSING` permission) remains
  defensive; the persistence layer is the real policy boundary.
- `source_contents` and `content_versions` are subject to source/contract
  retention.  Deleting a `ContentEvidence` object or its media before the
  retention deadline would destroy an audit trail; after a deadline, deletion
  is acceptable but must remove only unreferenced copies and keep the hash +
  access metadata required by dispute handling.
- If an access grant is revoked while a candidate is validated, the next
  monitoring cycle must mark the candidate as requiring revalidation; `VALIDATED`
  is not an eternal claim.
- Binary image retention is a separate policy question (copyright, contract,
  storage cost).  The design deliberately stores hashes and coordinates, not
  decoded pixels, in the evidence layer.

## 9. Migration plan (not applied)

1. Add `content_access_events` (or an equivalent permission audit table) with
   CHECK constraints and an index on `(content_version_id, purpose)`.  Validate
   upgrade, downgrade, and reapply on an isolated database.
2. Add `extraction_runs` idempotency key unique constraint and nullable
   `candidate_fingerprint`; backfill nothing.
3. Add `extraction_candidates` with FK to `extraction_runs`; optionally keep
   candidate payload as JSONB.
4. Add `validation_runs` if validation receipts are not folded into
   `extraction_runs`; do not reuse the extraction unique key.
5. Because the design is not approved for implementation, this ticket does
   not create the Alembic revision; only the in-memory contracts and tests are
   shipped.

The migration was not executed: no sanctioned table is part of the 005 schema,
and `AGENTS.md` separates contract implementation from schema approval.  If
approval is later given, the migration must be additive (no drops), use an
isolated scratch database for up/down/up, and confirm that no row is rewritten
silently.

## 10. Open decisions

- Whether `ContentEvidence` should be persisted as bytes at all, or only a
  signed reference plus an immutable object-store location.
- The retention class for OCR activity (OCR output is not content hash-covered
  unless explicitly included).
- The natural key for `extraction_candidates` and how validator receipts
  reference it.
- Whether one `extraction_runs` row can be reused across distinct sources or
  whether the key must include source identity.

# BRAND-03B-PREP — Review protection and read-only linkage planning

Status: implemented (2026-12-05)

## Scope

This step hardens the local review surface introduced by BRAND-03A and adds a read-only planning layer for operator-edited CSV review results. It does not remove or rewrite any existing review workbook, does not register a brand, does not change `stores.brand_id`, does not create or alter a source link, and does not perform any database migration.

## Review-file protection

`app/discovery/brand_review.py` now:

- refuses to overwrite an existing review file by default (`FileExistsError`);
- allows an explicit overwrite only when a caller passes `overwrite=True`;
- exposes `review_export_path(..., allowed_dir=..., overwrite=...)` so an entry point can validate its destination before a database scan or file write;
- escaping spreadsheet formula prefixes (`=`, `+`, `-`, `@`) in CSV cells as well as prefixing leading whitespace followed by a formula character;
- uses UTF-8 CSV output (with BOM for spreadsheet compatibility) and HTML escaping for rich sheets.

`scripts/brand_scan.py` adds `--review-overwrite` and restricts `--review-export` to the repository's Git-ignored `brand-review/` directory. Existing review files are refused rather than replaced. A stderr notice is printed before generating detailed material:

> Review exports contain store-level identifiers and display names. Confirm that the applicable provider terms and local data-handling policy permit a local copy before creating it; do not commit, publish, or share the file.

This permission notice is explicit but does not constitute a legal determination; the operator must perform the appropriate local approval.

The already-produced actual review files were not regenerated or modified. The `brand-review/` path stays excluded through `.gitignore`.

## Read-only linkage planning

The new module `app/discovery/review_links.py` imports an operator-edited CSV and produces a deterministic `LinkPlan` without executing `UPDATE`, `INSERT`, or `DELETE`:

- recognizes `APPROVED`, `PENDING`, `ON_HOLD`, and `REJECTED`;
- treats `review_decision` as the preferred approval field, with `review_status` as fallback;
- blocks an `APPROVED` row when `official_evidence` is empty;
- blocks an approval when the store ID is not present in the actual store set;
- blocks a store with approvals for more than one distinct brand;
- detects an existing `stores.brand_id`; an approved store linked to a different brand is reported as preserved, not overwritten;
- counts approved, pending, on-hold, rejected, blocked, missing-evidence, missing-store, existing-link, and conflicting-approval rows.

A separate CLI, `scripts/brand_review_plan.py --review-csv <path>`, performs the read-only DB checks and prints aggregate counts only. It opens the database read-only, rolls back, and does not print store names or identifiers. CSV approval status is never converted into a database write.

## Verification

- `tests/test_review_links.py` covers parsing, approval evidence, unknown stores, duplicate-brand conflicts, existing-link preservation, and rejected/pending decisions.
- `tests/test_brand_review.py` covers file protection, formula neutralization, overwrite refusal, path restriction, and the encoding of review records.
- Focused suite: 21 tests passed.
- Full DB-free suite: `551 passed, 42 skipped` (exit code 0).
- `ruff check .`: all checks passed.
- The existing real `brand-review/review-800m.csv` was re-read successfully by the planning path and remained pending-only; no existing review file was overwritten.

## Limitations

- The plan is a review artifact, not an executable transaction. A separate authorized application step is still required before any real brand association can be persisted.
- The local link check currently uses `stores.brand_id`; it does not perform source-link graph analysis.
- In-memory store state is capped by the normal query set; no pagination optimization was added because the review workbook is intentionally small.
- Existing review files that were exported before this step remain unchanged; new exports use the same paths only if `--review-overwrite` is explicitly supplied.

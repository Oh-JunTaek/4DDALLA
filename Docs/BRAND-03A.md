# BRAND-03A — Operator review workbook for brand candidates

Status: implemented (2026-12-05)

## Scope

BRAND-02B built the initial dictionary and connected it to the read-only service scan. BRAND-03A adds a local review layer without changing the candidate-generation algorithm or expanding the vocabulary.

The review layer keeps four distinct judgement boundaries:

1. **Vocabulary status** — each dictionary entry carries `UNVERIFIED` (or another explicit status). This describes the vocabulary's evidence state, not approval of any store.
2. **Association decision** — whether a store belongs to a brand. The review workbook starts every row at `PENDING`; no row is approved merely because one alias matched.
3. **Compatibility warning** — the provider service category (`카페`, `베이커리`, `음식점`, or unknown) is compared with the dictionary's declared categories. A mismatch is displayed as a warning; the row stays in the workbook and is never auto-accepted or deleted.
4. **Operator evidence** — free-form fields for official evidence, a decision, and review notes start blank and are never populated from matching alone.

A single dictionary match therefore remains a candidate requiring operator confirmation; multiple matches additionally carry an ambiguity flag. Existing `needs_operator_review` semantics in `brand_candidates.py` are unchanged for compatibility with the earlier pipeline.

## Review fields

Each row includes the:

- brand candidate name;
- store identifier and display name;
- matched alias and the match basis (normalized token window, or continuous compact string);
- observed service category and expected dictionary categories;
- category state and mismatch warning;
- ambiguity and conflict flags;
- dictionary verification status and note;
- blank official-evidence input;
- blank review decision input;
- default review status `PENDING`; and
- blank operator note.

The CSV columns mirror these fields; the HTML sheet adds a header legend that separates `UNVERIFIED` from store-level approval states.

## Local generation

Review files are generated only with an explicit operator request:

```text
.venv\Scripts\python.exe scripts/brand_scan.py --radius-m 800 --review-export brand-review\review-800m.csv
```

For HTML instead of CSV:

```text
.venv\Scripts\python.exe scripts\brand_scan.py --radius-m 800 --review-export brand-review\review-800m.html --review-format html
```

The command prints aggregate counts and the output path only. It does not print store
names, aliases, identifiers, or any row values. The export path defaults to no
output; review data is written only when `--review-export` is supplied.

Generated workbooks are placed under `brand-review/`, and that directory is
excluded from Git:

```text
brand-review/
```

Open generated files locally:

- CSV in a spreadsheet application (the file is UTF-8 with BOM so Korean labels display correctly in Excel);
- HTML by double-clicking or opening it with a browser.

The generated rows are snapshots. Changing the CSV does not alter a database; no
automatic import service is provided. A row's `PENDING` state is not a claim of
either approval or rejection.

## Data handling

The workbook includes store identifiers and display names because that is what an
operator needs to review the candidate. It is therefore a local artifact, not a
publishing surface. Before exporting, the operator must confirm that the applicable
provider use terms and local data handling policy permit creating a local copy; no
export should be shared externally or committed. The `brand-review/` directory is
ignored at the repository level so no review output is committed accidentally.
No summaries of provider raw rows beyond this review material are written.

## Real scan results

The 800 m scan reused the same read-only PostgreSQL boundary as BRAND-02B:

- SELECT-only scan with `BEGIN TRANSACTION READ ONLY` and rollback;
- no writes to the database, no migrations, no API calls outside PostgreSQL;
- no OCR, LLM, or local AI invocation.

The 800 m aggregate was unchanged at 3,139 total stores, 706 service-category stores, 14 candidate groups, 35 token-candidate stores, 7 dictionary-matched brands, 14 dictionary candidate stores, 8 overlapping stores, 6 dictionary-only stores, and 665 stores unmatched after dictionary filtering. The review workbook generated from this scan contained **14 candidate rows**. The file remains on this machine at `brand-review/review-800m.csv`; no store-level data is reproduced in this document.

## Verification

- Synthetic unit tests cover single-brand candidates, multi-brand ambiguity, vocabulary status separation, category mismatch and unknown category, compact-token matching, CSV schema, HTML escaping, CLI export behavior, and the ignore rule.
- `tests/test_brand_review.py`: 13 passed; existing brand-candidate tests continue to pass.
- Full DB-free suite: `543 passed, 42 skipped` (exit code 0).
- `ruff check .`: all checks passed.
- The real 800 m review file was produced in read-only mode; the file is excluded from Git and was not printed to the terminal.

## Limitations

- The dictionary remains an editorial seed; no official brand research was performed.
- Exact token and compact-string matching only; no fuzzy matching or semantic inference.
- Review status values are advisory; the workbook does not mutate `brands` or `store_brand_links`.
- The warning logic compares only the resolved provider category; an unknown service category is shown as informational rather than treated as a match or a rejection.
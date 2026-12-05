# BRAND-02B — Initial brand dictionary and real scan

Status: complete (2026-12-05)

## Scope

This step adds a static, region-independent starter vocabulary and connects it to the existing observation-backed service scan. It does not register a brand, assign `stores.brand_id`, alter any row, or call an external service. The initial dictionary is an editorial seed; its entries remain explicitly unverified.

## Data model and dictionary

A separate `app/discovery/brand_dictionary.py` module holds `INITIAL_BRAND_DICTIONARY` as a tuple of `BrandDictionaryEntry` records. Each record contains:

- the reviewed brand name;
- known alternate or English spellings;
- one or more service categories (restaurant, cafe, or bakery);
- an explicit verification status;
- a note or evidence marker.

The vocabulary currently contains 31 entries. Every entry uses `verification_status="UNVERIFIED"` and a note stating that official status and ownership were not verified. No external site was queried for this seed; the list is a conservative editorial starting point, not an entitlement claim. Generic category words such as "카페", "커피", "베이커리", or "음식점" are excluded as aliases.

## Identifier-related correction

`merge_brand_profiles` no longer lets a candidate canonical name overwrite an existing canonical name. It retains the existing name, unions aliases, preserves candidate ambiguity, and marks the merge as a conflict when the supplied canonical names differ without textual equivalence. A regression test covers both alias retention and the no-overwrite rule.

Isolation of unselected candidate clusters in `rank_brand_candidates` was made explicit as `deferred_store_ids`. The selected group keeps its real store identifiers; branch-cluster groups not promoted into one summary remain attached to a field in the returned row rather than being silently discarded. The test verifies that this deferred identifier set remains readable.

The stored `backend_store_ids` path continues to preserve strings/whole UUIDs; no integer conversion or truncation is invoked.

## Real scan

The scripts reuse the existing local PostgreSQL connection and the meter-scale geography predicate established by GEO-HOTFIX-01. DNS, web, SEMAS, OCR, LLM, and transaction writes are out of scope. The scan remains read-only.

For each radius, the runtime:

1. loads service-category store candidates within the radius;
2. runs the existing token-based candidate heuristic as a secondary indicator;
3. converts those candidate rows to filterable store records;
4. runs the initial vocabulary matcher;
5. computes overlap, dictionary-only additions, multi-brand matches, and remaining unmatched stores.

The scan reports aggregate counts only. Actual store names, addresses, and individual identifiers are not printed or written to Git.

## Results

| Metric | 800 m | 1,000 m |
|---|---:|---:|
| Seed dictionary brands | 31 | 31 |
| Brands with at least one matched store | 7 | 7 |
| Dictionary candidate stores | 14 | 15 |
| Storage-level token-candidate stores | 35 | 57 |
| Stores in both token and dictionary candidate sets | 8 | 9 |
| Dictionary-only stores | 6 | 6 |
| Stores matching more than one dictionary brand | 0 | 0 |
| Stores unmatched by token search | 671 | 843 |
| Stores unmatched by either method | 665 | 837 |

The vocabulary added six stores at each radius beyond the token heuristic, while eight or nine token-candidate stores also matched one dictionary entry. The differences are therefore visible at the record level but modest in aggregate; they do not justify treating dictionary match as proof of brand ownership.

## Verification

- Brand-related tests: `11 passed`
- Full DB-free suite: `530 passed, 42 skipped`, exit code `0`
- `ruff check .`: all checks passed
- Read-only real scan executed successfully at both radii
- No database writes, external collection, OCR, or model calls

The dictionary test suite verifies repository-local integrity: all entries have a non-empty brand name, service category, unverified marker, and note; none uses a generic category word as its name or alias. Actual categorical precision and cross-store consistency remain an operational review task.

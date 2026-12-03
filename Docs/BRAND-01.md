# BRAND-01 — Read-only brand candidate exploration

Status: complete (2026-12-03)

## Scope

This pass explores brand-name patterns in the existing local observation data. It does not register a brand, change `stores.brand_id`, alter service classification, or turn a repeated token into a confirmed identity. Candidate groups are review leads only.

## Service area and service category boundary

- The service center is the established test/product anchor `(37.4979, 127.0983)` for Seohyeon Station.
- Distances use the PostgreSQL/PostGIS `ST_DWithin` predicate on observation coordinates (WGS84 longitude, latitude), not Euclidean coordinates in Python.
- The service-target cohort uses only the already-documented supplier codes in `app/discovery/service_scope.py`: food-service large class `I2` plus precisely confirmed cafe (`I21201`) and bakery (`I20501`) subclasses.
- The existing `stores` table has no display-name column; candidate names come from the observation-level `display_name`. The implementation therefore reads one latest observation per store, applies the same token-normalization rules as the existing parser, and keeps distinct stores separate.

## Inputs and compatibility adjustment

The existing `BrandCandidateExplorer.build_candidates` path assumes a store-level canonical name. The observed schema does not have that column. Rather than introducing a second token matcher or rewriting the established candidate scoring/merge logic, the explorer gained an observation-backed method:

- `BrandCandidateExplorer.load_observation_candidates(latitude, longitude, radius_m, service_only=True)`.
- It joins `stores → provider_place_refs → place_observations`, filters candidates inside `ST_DWithin`, keeps the latest observation per store, and applies the existing token-grouping rules.
- Candidate rows retain UUID/string store identifiers. The `CandidateGroup.backend_store_ids` contract was widened from integer IDs to string identifiers, since this database uses UUIDs. No store-level write or rename was performed.

Detailed store names, addresses, and individual figures are deliberately not recorded in this document or printed by the diagnostic command.

## Actual aggregate results

Each query was executed against the same read-only local database using an explicit `BEGIN TRANSACTION READ ONLY` transaction. The two radius values are reported separately; no metric is inferred or backfilled.

| Metric | 800 m | 1,000 m |
|---|---:|---:|
| Total stores in radius | 3,755 | 3,755 |
| Service-target stores (`I2` food service) | 900 | 900 |
| Candidate groups | 24 | 24 |
| Distinct stores in candidate groups | 57 | 57 |
| Stores appearing in multiple candidate groups | 0 | 0 |
| Service-target stores not in a candidate group | 843 | 843 |

For both radii, `57 + 843 = 900`. The identical totals across the two radii reflect the current observation distribution; they do not imply that the two product query paths are interchangeable.

`CandidateGroup` here is a token-level grouping of at least two distinct stores. It is not a brand registration, does not establish legal ownership, and does not deduplicate branches beyond the store identity already present in the underlying relation. The multi-group metric is zero in this snapshot because the same store did not appear in two simultaneously emitted token groups; that result is not a claim that other association inconsistencies are impossible.

## Reproduction command

From the repository root:

```powershell
.venv\Scripts\python.exe scripts/brand_scan.py --radius-m 800
.venv\Scripts\python.exe scripts/brand_scan.py --radius-m 1000
```

The script accepts only the product radii `800` and `1000`. It opens an existing local PostgreSQL instance read-only, counts aggregate values, and exits without persistence.

## Verification

- `tests/test_brand_candidates.py`: `4 passed`
- Full DB-free suite: `523 passed, 42 skipped`; process exit code `0`.
- `ruff check .`: all checks passed.
- DB write operations: none. The scan uses no brand registration, no `stores.brand_id` update, no service-category mutation, and no identity re-resolution.

## Remaining limitations

- Candidate-group counts are heuristic review leads, not authoritative brand counts.
- The test/service center and the observation data remain locally supplied; product-time regulatory or supplier confirmation is outside this ticket.
- A store can legitimately have multiple observations; deduplication is by internal store identity and is deterministic for this scan. No attempt is made to merge distinct stores by name similarity.
- The 009 migration and observation data remain untouched.

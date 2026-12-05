# BRAND-01 — Read-only brand candidate exploration

Status: complete (2026-12-05; GEO-HOTFIX-01 included)

## Scope

This pass explores brand-name patterns in the existing local observation data. It does not register a brand, change `stores.brand_id`, alter service classification, or turn a repeated token into a confirmed identity. Candidate groups are review leads only.

## Geometry and center alignment

The initial scan called `ST_DWithin` on two `POINT` geometries carrying SRID 4326. PostGIS applies the supplied separation value in the units of the geometry's coordinate system; for longitude/latitude geometry that is effectively degrees, not metres. The second implementation explicitly casts both points to `geography(Point,4326)` and then calls `ST_DWithin`, matching the project's existing read-path implementation in `app/storage/read.py`. With geography input, PostGIS evaluates the supplied distance in metres.

The scan center was aligned with the documented real collection location rather than retained from the separate provider test fixture:

- latitude `37.3851167`
- longitude `127.1232944`

Those values appear in `Docs/LONG-RUN-03.md` as the coordinates used for the 800m/1km collection batches and in `Docs/FRONTEND_HANDOFF.md` as the serving-centre example. No new coordinate was invented for metric tuning.

A synthetic test compiles the generated query and verifies that each invocation uses `geography(POINT,4326)`, `ST_DWithin`, and the corresponding literal radius (`800` or `1000`). This catches a regression to a non-geography cast and confirms that radius values reach the query rather than being silently shared.

## Actual aggregate results

After correcting the geometry type and centre, the read-only scan produced:

| Metric | 800 m | 1,000 m |
|---|---:|---:|
| Total stores in radius | 3,139 | 3,755 |
| Service-target stores (`I2` food service) | 706 | 900 |
| Candidate groups | 14 | 24 |
| Distinct stores in candidate groups | 35 | 57 |
| Stores appearing in multiple candidate groups | 0 | 0 |
| Service-target stores not in a candidate group | 671 | 843 |

The 800m total now agrees with the previously documented 3,139-store collection batch, and the 1km total agrees with 3,755. Internal arithmetic is consistent at each radius: `35 + 671 = 706` and `57 + 843 = 900`. The earlier 3,755/3,755 result was caused by the degree-valued distance comparison, not by any data correction or substitution.

`CandidateGroup` is a token-level grouping of at least two distinct stores. It is not a brand registration, does not establish legal ownership, and cannot prove the correctness of a brand-owner relationship. The multi-group metric counts stores present in more than one emitted candidate group; the zero values in both snapshots do not establish that all possible identity conflicts are absent.

## Reproduction and verification

From the repository root:

```powershell
.venv\Scripts\python.exe scripts/brand_scan.py --radius-m 800
.venv\Scripts\python.exe scripts/brand_scan.py --radius-m 1000
```

The command accepts only the product radii `800` and `1000`, opens an existing local PostgreSQL instance read-only, and performs only aggregate `SELECT` operations. No brand registration or mutation is performed.

Verification completed:

- `tests/test_brand_candidates.py`: `5 passed`
- Full DB-free suite: `524 passed, 42 skipped`; process exit code `0`
- `ruff check .`: all checks passed
- Database write operations: none

## Remaining limitations

- `CandidateGroup` counts are heuristic review leads rather than authoritative brand identities.
- The scan uses observation names and supplier category codes; it does not infer ownership or mutate underlying records.
- A store may have multiple observations across batches. Deduplication remains by internal store identity, not by name similarity.
- The 009 migration and all existing brand/observation data remain unchanged.

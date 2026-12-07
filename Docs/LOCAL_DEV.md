# Windows Local Development Guide (Bootstrap)

- Status: bootstrap baseline (P1-01A). Commands target Windows + PowerShell.
- Scope note: this guide covers the frontend and the FastAPI app; the default test suite is DB-free. Local Docker/PostgreSQL dev setup proceeded separately under approval (P1-DB-01B/02/02B - see `Docs/HANDOFF.md`): `docker/compose.yaml`, container `4ddalla-db`, loopback `127.0.0.1:5432`, PostgreSQL 17.12 + PostGIS 3.7. Local development only - not a production deployment. Validation limits and re-check procedure: handoff sections G/J.

## Prerequisites (verified versions)

- Python 3.11 (baseline: 3.11.9)
- Node 24 (baseline: 24.21.0); engine requirements of the pinned tools: Vite 8.3.8 `^20.19.0 || >=22.12.0`, Vitest 5.1.0 `^22.12.0 || ^24.0.0 || >=26.0.0`
- Git 2.55+ (repo workflow: `main` = 승인된 안정 기준선, `develop` = 개발 - `AGENTS.md`)
- 설계 기준선 정적 분석: 이 로컬 개발 환경에서 `python -m pip check`는 `No broken requirements found.`로 통과했고, 체크섬 검사나 새로 추가된 런타임 의존성은 없었다.
- 현재 확인되지 않은 별도 실험 도구(`rapidocr*` 계열 등)는 일반 런타임의 필수 요소가 아니므로 이 문서에 의존성을 추가하지 않고, 사용하는 경우에만 해당 선택 스택을 별도 venv에 두는 방식을 유지한다.
- Apple Silicon(macOS) 이전 시 호스트 도구 설치·경로는 `Docs/MACOS_SETUP.md`를 별도로 따른다. 이 문서의 Windows 경로·PowerShell 예시는 Apple Silicon에 그대로 적용하지 않는다.

## Verified local environment (ENV-01, 2026-12-03)

- Repository root: `C:\Users\wns53\Documents\GitHub\4DDALLA` (confirmed with `git rev-parse --show-toplevel`).
- Existing `.venv` was selected; its interpreter is `C:\Users\wns53\Documents\GitHub\4DDALLA\.venv\Scripts\python.exe` (Python 3.11.9).
- A separate `venv\` directory was checked and does not exist. The existing `.venv` was already functional and was not reinstalled.
- Verified tool versions: `pip 24.0`, `pytest 9.2.0`, SQLAlchemy 2.0.57, psycopg 3.3.9, Ruff 0.17.4.
- The `app` package imports successfully from this interpreter. Use explicit interpreter paths rather than the activation script:

```powershell
.venv\Scripts\python.exe --version
.venv\Scripts\python.exe -m pip --version
.venv\Scripts\python.exe -m pytest --version
.venv\Scripts\python.exe -c "import sqlalchemy, psycopg, app"
.venv\Scripts\ruff.exe --version
```

## Setup

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1          # if blocked by ExecutionPolicy: use -ExecutionPolicy Bypass, or skip activation and use full paths
.venv\Scripts\python.exe -m pip install -r requirements.txt
cd frontend
npm install                          # generates package-lock.json
```

## Run

```powershell
# backend (from repo root)
.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
# -> GET http://127.0.0.1:8000/health  (expect {"status":"ok"})

# frontend (new terminal)
cd frontend
npm run dev                          # Vite dev server, default http://localhost:5173
```

## Verify

```powershell
.venv\Scripts\ruff.exe check .
.venv\Scripts\python.exe -m pytest
cd frontend
npm run test                         # Vitest
npm run build                        # Vite production build
# DB checks are explicit/opt-in - a skip is environment-driven, never "passed":
#   1) default run: .venv\Scripts\python.exe -m pytest        # DB-free (DB groups skip without env by design)
#   2) live dev DB: DATABASE_URL from local gitignored docker/.env (value never printed/committed)
#      -> .venv\Scripts\python.exe -m pytest tests/test_db_layer.py -v   # missing env / failed connect = not skipped - report as fail/incomplete
#   3) isolated migration round-trip (opt-in, DDALLA_TEST_ISOLATED_MIGRATION_DB): rerun 2) with the flag on
#      guard: loopback + 5432 + postgresql+psycopg + non-protected DB only; own scratch DB is created/dropped; downgrade base never against a general DB
#   4) read-only database diagnostics: .venv\Scripts\python.exe scripts/db_diag.py
#      reads docker/.env in-process, opens an explicit READ ONLY transaction, and prints only aggregate counts
#   5) read-only brand candidate scan (aggregate counts only): .venv\Scripts\python.exe scripts/brand_scan.py --radius-m 800
#      use --radius-m 1000 for the optional radius; names/addresses/individual rows are never printed
# CI (.github/workflows/ci.yml) is unchanged - default run stays DB-free
```

Optional type check: `cd frontend; npx tsc --noEmit` (TypeScript 7.0.2).

## Notes & gotchas

- Default suite is DB-free; DB-dependent tests exist (P1-DB-02/02B, P1-DB-HARDEN-01) - see Verify. Environment-driven skips are not passes; missing env / failed connect must be reported, not skipped over.
- Docker/PostgreSQL local dev DB: built and validated locally under approval (2026-11-15/16, P1-DB-01B/02/02B - HANDOFF sections G/J): image tag exists; container `4ddalla-db` via Compose; loopback `127.0.0.1:5432`; PostgreSQL 17.12; PostGIS 3.7 (USE_GEOS/USE_PROJ/USE_STATS=1); named volume survives restart (data preserved). Local development only - not a production deployment. 2026-11-17: db `healthcheck` added; `docker compose config` parse verified (no interpolation; container runtime health behavior not re-verified).
- Secrets: keep real values out of Git; `.env`/`.env.*` are gitignored,
  `.env.example` files remain as templates (AGENTS.md §5.4).
- Line endings: repo has `core.autocrlf=true`; Git normalizes on commit and
  converts on checkout. If a toolchain ever needs LF-checkout, decide
  `core.eol`/`core.autocrlf` explicitly rather than mixing.
- Ports: backend 8000, Vite default 5173 — change if occupied.
- BRAND-01 status (2026-12-03): `tests/test_brand_candidates.py` now passes against the completed
  candidate aggregation API (`merge_brand_profiles`, `rank_brand_candidates`, and token
  normalization). `ruff check .` is clean. The full DB-free suite reports
  `523 passed, 42 skipped`.
- This document is a guide, not a claim that all steps were machine-verified
  in CI; remote CI runs only after push/pull (not approved yet).

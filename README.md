# Tesseract Central

Everything-as-a-Ticket organisational operating system, built as a custom Frappe app (`apps/tesseract_central`) with a Vue 3 + TypeScript SPA (`frontend/`).
Master specification: [`Tesseract_Central_Claude_Handoff.md`](Tesseract_Central_Claude_Handoff.md). Progress: [`docs/IMPLEMENTATION_STATUS.md`](docs/IMPLEMENTATION_STATUS.md). Decisions: [`docs/adr/`](docs/adr/).

**Status:** Phase 0 and Ticketing Slice 1 + most of Slice 2 implemented and tested on synthetic data. Nothing is production-ready; no real employee data has been imported.

## Quick start (Windows, Docker Desktop)

```powershell
cd infrastructure/dev
./tc.ps1 bootstrap        # one-time: pinned bench (Frappe v15.128.0), dev site tc.localhost, test site test.localhost
./tc.ps1 build-frontend   # builds the SPA into the app's public folder
./tc.ps1 seed             # SYNTHETIC world (fictional people; real department labels, Draft)
./tc.ps1 serve            # http://tc.localhost:8000/tc  (log in as e.g. hod_eng_t@tc-synth.example; password printed by seed)
./tc.ps1 test             # 187 backend tests
```

Concurrency check against real parallel DB connections:
`bench --site tc.localhost execute tesseract_central.tests.concurrency_check.run`.

## Private data
`data/private/` and all `*.xlsx` / `*.csv` are git-ignored. The real workbooks are used only through the admin-only import preview (`tc_admin/imports.py`); automated tests use generated synthetic workbooks. Real people are never created without explicit HR confirmation, and imports only create *unverified people* and *proposed memberships*.

## Layout
- `apps/tesseract_central/tesseract_central/` — `tc_organisation`, `tc_identity`, `tc_clients`, `tc_projects`, `tc_workflows`, `tc_ticketing` (DocTypes + service code), `permissions/`, `api/`, `seed/`, `tc_admin/`, `tests/`
- `frontend/` — Vue 3 + TS SPA, built to `public/frontend`, served at `/tc`
- `infrastructure/dev/` — pinned docker compose + `tc.ps1`
- `docs/` — ADRs, architecture, security/permission model, API contract, runbooks

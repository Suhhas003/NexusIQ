# NexusIQ — Progress Checklist

Status is recorded only after code, persistence and tests exist and were run. Last updated 2026-12-03.

## Milestone status

| M | Scope | Status |
|---|---|---|
| M0 | Repository inspection, implementation plan, traceability matrix | ✅ Done — [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) |
| M1 | Foundation: FastAPI, DB, Alembic, auth, orgs, RBAC, audit, health, Next.js shell, CI | ✅ Done (see verification below) |
| M2 | Data Hub: CSV/XLSX ingestion, mapping, validation, versioning, P2P/O2C entities, synthetic demo company | ⏳ Next |
| M3 | C1 Process reconstruction, ledger, reconciliation, business graph | ☐ |
| M4 | C2 Evidence readiness + VOI | ☐ |
| M5 | C3 Causal spillover intervention (synthetic ground truth, DoWhy/EconML) | ☐ |
| M6 | C4 CP-SAT planner + SimPy stress tests + replanning | ☐ |
| M7 | C5 Decision Assurance Records, approvals, outcomes; reports; guarded copilot | ☐ |
| M8 | Experiments E1–E6, baselines B0–B4, ablations, E2E, deployment | ☐ |

## Definition-of-done tracker (master instruction §11)

| # | Capability | Status |
|---|---|---|
| 1 | Register and sign in | ✅ API + UI + tests |
| 2 | Create an organization | ✅ API + UI + tests |
| 3 | Upload real business datasets | ☐ M2 |
| 4 | Inspect and validate imported records | ☐ M2 |
| 5 | View reconstructed P2P/O2C workflows | ☐ M3 |
| 6 | Explore financially reconciled state | ☐ M3 |
| 7 | Submit a business decision request | ☐ M4 |
| 8 | Receive evidence-readiness results | ☐ M4 |
| 9 | Inspect missing information / abstention reasons | ☐ M4 |
| 10 | Compare causally informed intervention alternatives | ☐ M5 |
| 11 | Generate a feasible action sequence | ☐ M6 |
| 12 | Stress-test the plan | ☐ M6 |
| 13 | Approve, reject or modify the plan | ☐ M7 |
| 14 | Inspect a persistent Decision Assurance Record | ☐ M7 |
| 15 | Compare planned vs actual/simulated outcomes | ☐ M7 |
| 16 | Export decision and business reports | ☐ M7 |

## M1 verification (2026-12-03, local Windows machine)

* `backend: pytest` → **13 passed** (SQLite; schema created by running Alembic migrations, including a test that migrations match ORM models).
* `frontend: vitest run` → **11 passed**; `eslint` clean; `tsc --noEmit` clean; `next build` succeeded.
* Manual browser check against running servers: register → login → create organization → app shell → Settings (members, audit trail) → placeholder screen; no horizontal scroll at 375 px.
* CI workflow runs backend tests against **PostgreSQL 16** and checks upgrade/downgrade/upgrade of migrations. **GitHub Actions run 47089168037: backend ✅, frontend ✅** (first run failed because the `alembic` console script could not import `app`; fixed with `prepend_sys_path`).
* Local PostgreSQL 16 installed (Windows service `postgresql-x64-16`). Dev database `nexusiq` migrated; `pytest` against `nexusiq_test` → **13 passed**. `/health` reports `postgresql`.

## Still simulated / not implemented

* All research screens (C1–C5) show an explicit "Not implemented yet" state with no data.
* Executive Overview shows workspace and system status only; no KPIs until M3.

## Known limitations and technical debt

* Smart App Control was turned off on the development machine (2026-12-03); pandas, PM4Py, OR-Tools and DoWhy now import locally. Rollup is still pinned to `@rollup/wasm-node` via npm `overrides` (harmless; can be removed later).
* Access token stored in `localStorage` (prototype). Hardening: httpOnly cookie session + CSRF protection.
* No login rate limiting / account lockout yet.
* No invitation flow: members must register before an Owner/Admin adds them by email.
* Deployment database (Neon/Supabase) not yet provisioned; local and CI use PostgreSQL 16. SQLite remains supported only as a fallback for quick local runs.

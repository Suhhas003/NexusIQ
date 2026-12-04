# NexusIQ — Progress Checklist

Status is recorded only after code, persistence and tests exist and were run. Last updated 2026-12-03.

## Milestone status

| M | Scope | Status |
|---|---|---|
| M0 | Repository inspection, implementation plan, traceability matrix | ✅ Done — [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) |
| M1 | Foundation: FastAPI, DB, Alembic, auth, orgs, RBAC, audit, health, Next.js shell, CI | ✅ Done (see verification below) |
| M2 | Data Hub: CSV/XLSX ingestion, mapping, validation, versioning, P2P/O2C entities, synthetic demo company | ✅ Done (see verification below) |
| M3 | C1 Process reconstruction, ledger, reconciliation, business graph | ✅ Done (see verification below) |
| M4 | C2 Evidence readiness + VOI | ⏳ Next |
| M5 | C3 Causal spillover intervention (synthetic ground truth, DoWhy/EconML) | ☐ |
| M6 | C4 CP-SAT planner + SimPy stress tests + replanning | ☐ |
| M7 | C5 Decision Assurance Records, approvals, outcomes; reports; guarded copilot | ☐ |
| M8 | Experiments E1–E6, baselines B0–B4, ablations, E2E, deployment | ☐ |

## Definition-of-done tracker (master instruction §11)

| # | Capability | Status |
|---|---|---|
| 1 | Register and sign in | ✅ API + UI + tests |
| 2 | Create an organization | ✅ API + UI + tests |
| 3 | Upload real business datasets | ✅ CSV/XLSX API + UI + tests |
| 4 | Inspect and validate imported records | ✅ Row-level report, profile, lineage, record browser |
| 5 | View reconstructed P2P/O2C workflows | ✅ Variants, DFG, conformance, case view |
| 6 | Explore financially reconciled state | ✅ Ledger, roll-forwards, matching, exceptions, graph |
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

## M2 verification (2026-12-03, local Windows machine, PostgreSQL 16)

**Backend tests.** `pytest` against `nexusiq_test` → **30 passed**: 13 from M1, 14 in `test_ingestion.py`, 3 in `test_synthetic_demo.py`. They cover:
- templates and CSV download;
- upload → validate → commit → records with lineage;
- manual mapping for unrecognised headers, and invalid-mapping rejection;
- row errors: duplicate key, invalid number, non-ISO date, missing required, currency mismatch, out of range, PO header conflict;
- warnings kept: promised before order, unmatched reference;
- references resolving after master data is committed;
- naive-time conversion from org timezone to UTC;
- versioning: duplicate-upload 409, upsert on a new version, committed versions immutable, kind mismatch;
- XLSX;
- parse errors;
- a commit with no accepted rows fails the job without corrupting the version;
- payment direction vs invoice type;
- deterministic event ids;
- tenant isolation;
- unauthenticated upload rejected;
- generator determinism and internal consistency (inventory and cash roll-forwards);
- the demo seed through the real pipeline, plus idempotent reload and the INR-only guard.

**Frontend.** `vitest run` → **16 passed** (3 new for job polling, 2 new for the multipart upload and query strings). `eslint` and `tsc --noEmit` are clean.

**Browser check.** Run in the demo org against a PostgreSQL dev DB (migrated to `0002_data_hub`):
- **Load ABC Retail demo** created 12 synthetic datasets. Payments: 270 accepted, 1 rejected (`duplicate_key` PAY-00006, row 271 vs row 6). Goods receipts: 29 accepted, 1 warning (GRN-99999 → unknown PO).
- Record counts after the load: 3 suppliers, 12 customers, 8 products, 25 POs, 29 receipts, 397 sales orders / 858 lines, 852 fulfilments, 422 invoices, 270 payments, 16 inventory snapshots, 2 cash balances, 1,536 events.
- Version detail showed the issues, rows (source and normalized), field profile and ordered lineage.
- A CSV with unrecognised headers was auto-mapped for 3 of 4 required fields. After mapping the missing field in the UI, it validated to 1 accepted and 1 rejected (`invalid_number`).
- That test dataset (*Browser test - products*) was left **uncommitted** so the demo company's records stay clean.
- The page had no horizontal overflow at the pane width.

**CI.** GitHub Actions run 47096455985 on commit 9b6c676: backend ✅ (PostgreSQL 16, migrations up/down/up), frontend ✅ (lint, tests, `next build`, typecheck).

**Bugs found and fixed during M2 testing:**
- Unique-constraint names collided across tables on PostgreSQL. They are now table-prefixed.
- With `autoflush=False`, raw rows were not visible to validation on upload.
- Lineage order tied on equal timestamps. Added a per-version `seq` column.

**Not exercised in the browser:** the Commit button on a user upload, which would have added test records to the demo company. It uses the same commit endpoint and job polling as the demo load, and the backend tests cover commit.

## M3 verification (2026-12-04, local Windows machine, PostgreSQL 16)

**Backend tests.** `pytest` → **49 passed**: 30 from M1–M2, 13 in `test_c1_ledger.py`, 6 in `test_c1_api.py`.

`test_c1_ledger.py` runs the pure C1 functions on hand-built records. It covers:
- every entry balancing, and the trial balance balancing;
- ledger balances equal to the rolled-forward cash and stock at standard cost;
- KPI arithmetic;
- purchase price variance;
- unvaluable SKUs;
- unapplied payments going to suspense accounts;
- out-of-period events;
- inventory and cash roll-forward mismatches, and minimum-reserve breaches;
- three-way match: variance, receipt without PO, over-receipt;
- order-to-cash, with the discount as a fraction and no false positive;
- overdue items and overpayment;
- PM4Py variants and DFG, and precedence violations;
- observed supplier lead time when none is declared;
- graph edge types, impact paths and exposure, and missing nodes.

`test_c1_api.py` runs on the demo company loaded through ingestion. It covers:
- the error-level exceptions are **exactly** the three injected problems:
  - `receipt_without_po` GRN-99999;
  - `inventory_mismatch` SKU-D −40;
  - `price_variance` on the PO of AP-00218, at 6.0 % ± 0.1;
- ledger cash equals the generator's closing cash;
- process conformance passes;
- overdue receivables for CUST-006 and CUST-012;
- SUP-03's lead time observed although undeclared;
- trial balance and `as_of` openings, the journal filters and KPIs;
- the process overview and case detail with journal entries;
- graph search, neighbourhood truncation and impact;
- the stale flag after new data, and pruned postings for old runs (410);
- RBAC: analysts cannot run reconciliation;
- tenant isolation;
- a failed run on an org with no data;
- the synthetic-only reset.

**Frontend.** `vitest run` → **19 passed**. `eslint` and `tsc --noEmit` are clean.

**Dry run on the dev demo data:**
- 1,582 journal entries; trial balance 7,308,745.00 = 7,308,745.00.
- Revenue 1,128,175.00, COGS 874,265.00, gross margin 22.51 %.
- Ledger cash 1,567,701.00 equals the generator's closing cash.

**Browser check.** Run as the demo owner on the existing dev demo data, which was loaded with the old generator:
- Explorer → **Run reconciliation** completed with a balanced ledger, 3 errors (exactly the injected ones), 19 warnings and 1 info.
- The 19 warnings are 6 overdue-receivable customers and the 13 ship-before-order timing defects that are really present in that old data.
- The Processes tab rendered the PM4Py directly-follows graph (pm4py 2.7.23.16).
- Dependency Graph: 1,564 nodes and 3,138 edges; PO-99999 is listed as missing. The impact trace from SUP-03 reached 199 objects and ₹40,200.00 of open payables.
- Executive Overview showed the reconciled KPIs and the weekly chart, with no horizontal overflow.

**CI.** GitHub Actions run 47259431629 on commit 5fd2e49: backend ✅ (PostgreSQL 16, migrations up/down/up), frontend ✅.

**Bugs found and fixed during M3:**
- The synthetic generator could timestamp a same-day shipment before its sales order (13 cases at seed 42). The conformance check found it. The fix keeps the random sequence, so all quantities and amounts are unchanged.
- Generated events now carry stable ids such as `SHIP:SHP-00001`, so regenerated data updates existing events in place.
- Order-to-cash matching first read `discount_pct` as a percentage. The template defines it as a fraction.
- Opening entries are now dated the day before the period starts, so trial-balance `as_of` gives true opening balances.

## Still simulated / not implemented

* All research screens (C1–C5) show an explicit "Not implemented yet" state with no data.
* Executive Overview shows workspace and system status only; no KPIs until M3.
* The ABC Retail company is **synthetic** (`is_synthetic` on every dataset and record).
  - Its promotion effects (SKU-A own +45%, substitute SKU-B −25%, complement SKU-C +30%) are set by construction as ground truth for Phase 5.
  - It produces no stockouts with seed 42. A demand surge is still needed for the flagship replenishment decision (planned for M4).
* C1 values inventory at standard cost and assumes zero opening receivables and payables (stated in every run's assumptions).
* PM4Py is AGPL-3.0 licensed and prints a licence banner on import. That is acceptable for an academic project; commercial use would need review.
* A reconciliation run takes about 12 s on the demo data, most of it PM4Py import and discovery. It runs as a background job.
* The dependency graph is rebuilt per data fingerprint and cached in process memory, so it is not shared across workers.

## Known limitations and technical debt

* Smart App Control was turned off on the development machine (2026-12-03); pandas, PM4Py, OR-Tools and DoWhy now import locally. Rollup is still pinned to `@rollup/wasm-node` via npm `overrides` (harmless; can be removed later).
* Access token stored in `localStorage` (prototype). Hardening: httpOnly cookie session + CSRF protection.
* No login rate limiting / account lockout yet.
* No invitation flow: members must register before an Owner/Admin adds them by email.
* Ingestion runs in FastAPI background tasks plus a `jobs` table, not a separate worker. A server restart mid-job leaves the job `running`; there is no automatic recovery yet.
* No FX conversion: rows in a currency other than the org base currency are rejected.
* Dates must be ISO. Ambiguous formats such as `01/09/2026` are rejected rather than guessed.
* Datasets and versions cannot be deleted from the UI or API yet.
* The field profile counts unparseable values as missing (for example, the rejected `abc` cost counts as missing).
* Deployment database (Neon/Supabase) not yet provisioned; local and CI use PostgreSQL 16. SQLite remains supported only as a fallback for quick local runs.

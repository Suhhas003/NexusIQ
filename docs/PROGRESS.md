# NexusIQ — Progress Checklist

Status is recorded only after code, persistence and tests exist and were run. Last updated 2026-12-04.

## Milestone status

| M | Scope | Status |
|---|---|---|
| M0 | Repository inspection, implementation plan, traceability matrix | ✅ Done — [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) |
| M1 | Foundation: FastAPI, DB, Alembic, auth, orgs, RBAC, audit, health, Next.js shell, CI | ✅ Done (see verification below) |
| M2 | Data Hub: CSV/XLSX ingestion, mapping, validation, versioning, P2P/O2C entities, synthetic demo company | ✅ Done (see verification below) |
| M3 | C1 Process reconstruction, ledger, reconciliation, business graph | ✅ Done (see verification below) |
| M4 | Design system + M1–M3 restyle; C2 Evidence readiness + VOI | ✅ Done (see verification below) |
| M5 | C3 Causal spillover intervention (synthetic ground truth, DoWhy/EconML) | ✅ Done (see verification below) |
| M6 | C4 CP-SAT planner + SimPy stress tests + replanning | ✅ Done (see verification below) |
| M7 | C5 Decision Assurance Records, approvals, outcomes; reports; guarded copilot | ✅ Done (see verification below) |
| M8 | Experiments E1–E6, baselines B0–B4, ablations, E2E, deployment | ✅ Done (see verification below; hosting needs your accounts) |

## Definition-of-done tracker (master instruction §11)

| # | Capability | Status |
|---|---|---|
| 1 | Register and sign in | ✅ API + UI + tests |
| 2 | Create an organization | ✅ API + UI + tests |
| 3 | Upload real business datasets | ✅ CSV/XLSX API + UI + tests |
| 4 | Inspect and validate imported records | ✅ Row-level report, profile, lineage, record browser |
| 5 | View reconstructed P2P/O2C workflows | ✅ Variants, DFG, conformance, case view |
| 6 | Explore financially reconciled state | ✅ Ledger, roll-forwards, matching, exceptions, graph |
| 7 | Submit a business decision request | ✅ API + UI + tests |
| 8 | Receive evidence-readiness results | ✅ Gates, provenance, VOI, hashed snapshots |
| 9 | Inspect missing information / abstention reasons | ✅ Reasons, information requests, submissions |
| 10 | Compare causally informed intervention alternatives | ✅ Estimates with labels, refutations, margin/stock scenario, ground-truth benchmark |
| 11 | Generate a feasible action sequence | ✅ CP-SAT alternatives, ordered actions, constraint report, infeasibility explanation |
| 12 | Stress-test the plan | ✅ SimPy scenarios, as-planned vs replanned, cash fan chart |
| 13 | Approve, reject or modify the plan | ✅ Gates, four-eyes, acknowledgements, revisions |
| 14 | Inspect a persistent Decision Assurance Record | ✅ Hashed record, cited artifacts, hash-chained trails, verification |
| 15 | Compare planned vs actual/simulated outcomes | ✅ Simulated vs baseline with CI; observed waterfall + matched baseline |
| 16 | Export decision and business reports | ✅ 8 reports, HTML/CSV/JSON, role-gated, audited |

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

## M4 verification (2026-12-04, local Windows machine, PostgreSQL 16)

**Design.** New design system ([DESIGN.md](DESIGN.md)): night/mint auth screens with the glass N mark, light loader,
dark glowing sidebar, top bar with global search (`/`), redesigned dashboard (KPI cards with change chips and
sparklines, weekly chart with series tabs, purchase-order matching donut, open anomalies, recent activity), and
restyled Data Hub, dataset pages, Explorer, Graph, Settings and placeholders. The Dependency Graph gained a 2D/3D
toggle and a `?node=` link target used by global search.

**C2 backend** ([EVIDENCE.md](EVIDENCE.md)). Migration `0004_c2_evidence` adds `decision_requests`,
`evidence_snapshots` and `evidence_submissions` (up/down/up checked). `GET /overview/kpis` now also returns
purchase-order matching counts and a week-on-week trend.

**Backend tests.** `pytest` → **68 passed**: 49 from M1–M3 plus 16 in `test_c2_evidence.py` and 3 in `test_c2_api.py`.
- `test_c2_evidence.py` covers every gate and readiness path, each recommended action (proceed, request, conservative
  alternatives, abstain for a non-acquirable gap and for a missed deadline), stale and disputed stock, submissions,
  VOI cross-fitting, cash-reserve breaches and content hashing.
- `test_c2_api.py` runs on the demo company:
  - SKU-A is READY → PROCEED;
  - SKU-C is CONDITIONAL because SUP-03's lead time is only observed;
  - SKU-D is disputed (spread 40);
  - a request dated 2027-01-05 is INSUFFICIENT (stale stock and cash), turns CONDITIONAL after submissions, keeps
    4 snapshots, and writes the audit entries;
  - validation, RBAC and tenant isolation.

**Frontend.** `vitest run` → **19 passed**; `eslint`, `tsc --noEmit` and `next build` are clean.

**Browser check** (demo owner, 1440×900 and narrow widths):
- sign-in renders on the night background;
- the dashboard shows the reconciled KPIs (revenue ₹11,28,175.00, gross margin 22.51 %, closing cash ₹15,67,701.00,
  3 open errors), the 96 % PO-match donut and the activity timeline, with no horizontal overflow;
- Evidence → *Preview without saving* for SKU-C showed CONDITIONAL → Conservative alternatives, 90 % completeness,
  the provenance checklist, the lead-time VOI row and the order alternative;
- the graph opened from `?node=supplier:SUP-03` and rendered in 2D and 3D at depth 1 and 2;
- Explorer and Data Hub render in the new style.

No decision requests were created in the demo organization during the check; the preview endpoint saves nothing.

**CI.** GitHub Actions run 47276746419 on commit 5835f96: backend ✅ (PostgreSQL 16, migrations up/down/up), frontend ✅.

## Fix: open purchase orders in replayed contribution (2026-12-17)

* **Bug.** The plan's contribution left out the cost of purchase orders that were already open before the plan, but the
  SimPy replay (stress test and simulated outcomes) charged it. With open orders, a plan looked worse than predicted.
  Found on the M5 Walmart data: a four-product decision read `BELOW_PREDICTION` by USD 4,499, of which USD 4,460 was
  this cost.
* **Fix.** The replay now treats those orders as committed, as the prediction does: they are still paid in cash, and one
  due inside the horizon but still late at its end is valued at cost. Engine versions `c4-planner-2` and
  `c5-outcomes-2`. Plans, cash paths and the differences between policies do not change.
* **Check on the same saved decision** (local copy): now `MET_PREDICTION`, USD 15,346 against USD 15,385; the lead over
  the reorder-point rule is unchanged at USD 26 [13, 39]. The record's integrity checks still pass.
* **Not affected:** ABC Retail (no open orders at the plan start) and the published experiments (their planning
  problems have no open orders).
* **Old results stay as they were made.** Re-run a stress test or an outcome to get the corrected figures.
* **Tests.** 5 new cases in `tests/test_replanning.py`; the two with an open order arriving in the horizon fail on the
  old code. Full backend suite: **172 passed**.
* **CI.** GitHub Actions run 50035614271 on commit 3790331: backend ✅, frontend ✅.

## Deployment and Next.js security upgrade (2026-12-06)

* **Deployed:** database on Neon (PostgreSQL 18, US East Ohio), API on Render (`render.yaml`, region Ohio), web app on
  Vercel (root directory `frontend`). On first start the API ran all migrations on Neon (schema `0009`) and `/health`
  reports the database connected. The first request after the free instance sleeps took about 90 s.
* **Security upgrade:** Vercel blocked the first production deployment because Next.js 15.5.4 is affected by
  CVE-2025-66478. Next.js is now 15.5.29 (latest 15.5 patch), React and react-dom 19.1.10, eslint-config-next
  15.5.29; `npm audit fix` updated sharp. Lint, unit tests, production build and type check pass; the app was
  checked in the browser.
* **CI.** GitHub Actions run 47626314455 on commit 2878196: backend ✅, frontend ✅.
* **Real data on the live site:** the three real-data organizations were loaded into Neon from a developer machine
  with `python -m app.services.adapters load` (owner: the live account), not through the web upload: BPI 2019 (30,693
  events, 126 s), M5 CA_1 FOODS_3 (26,257 rows, 12 files, 243 s) and Online Retail II (135,574 rows, 12 files, 683 s).
  0 rows rejected; each first reconciliation balanced with 0 errors and 0 warnings for M5 and Online Retail II. The
  database is 283 MB of the plan's 1 GB. Re-running reconciliation or planning on the Online Retail II organization may
  exceed the 512 MB of Render's free instance; this was not tested.

## Policy-aware P2P conformance (2026-12-05)

C1 used one reference process for every purchase-order item, so on the real BPI 2019 log it flagged items whose
policy allows the invoice before the goods receipt: only 3.1 % of its 354 flagged items were real violations (E8).

* **Event log:** new optional field `matching_policy` (THREE_WAY_AFTER_GR, THREE_WAY_BEFORE_GR, TWO_WAY,
  CONSIGNMENT); migration `0009_c1_matching_policy`. Blank keeps the previous behaviour.
* **C1:** each P2P case is checked against the order its policy requires (`POLICY_PRECEDENCE` in
  `app/services/c1/process.py`, table in [RECONCILIATION.md](RECONCILIATION.md)). Findings name the policy; the
  process summary counts cases per policy, and the Processes tab lists them.
* **BPI adapter:** maps each item category to the policy. The converted sample was regenerated (same 5,035 items).
* **E8, rerun on the real log:** policy-aware, 12 items flagged, 11 of them real violations (precision 91.7 %
  [64.6, 98.5], recall 11/11); the ablation without the policy reproduces the previous 354 flags and 3.1 %. On the
  two rules the policies define, precision and recall are both 11/11. This gain is largely by construction: the
  policy rules and E8's reference encode the same reading of the item categories, so it shows that C1 applies a
  stated policy correctly on real data, not that the reading is right.
* **Tests:** one case per policy (allowed and violating orders, plus a case without a policy); the adapter test
  checks the mapped policy. All backend and frontend tests, lint and type checks pass.
* **Checked in the app** (dev database): the BPI sample was loaded as a new organization, "BPI Challenge 2019
  purchasing log (real, every 50th item)", under the demo owner (0 rows rejected, ledger balanced). The Processes tab
  shows 12 cases violating order and the cases per policy (4,400 invoice before receipt, 314 invoice after receipt,
  300 consignment, 21 two-way).

**CI.** GitHub Actions run 47516105062 on commit 194c714 (migration 0009 up/down/up on PostgreSQL 16): backend ✅,
frontend ✅.

## Data label for real sales with rebuilt finance (2026-12-05)

Organizations loaded from a completed public dataset used to show a bare "Synthetic data" badge, which hid that their
sales are real. The backend now names an organization's data mix (`app/services/datamix.py`, from the committed
datasets' kinds and synthetic flags) and returns it with each membership from `/auth/me`; reports use it for their data
label.

* **Screens:** results in such an organization show **"Real sales + rebuilt finance"** (amber, with a hover text saying
  what was rebuilt); reconstructed datasets show **"Rebuilt (assumed)"**; real datasets show no badge. A fully generated
  organization still shows "Synthetic data". The Process & finance run badge and the value-of-information card now use
  the same badge.
* **Reports:** `data_label` is `REAL_SALES_REBUILT_FINANCE` for these organizations (`MIXED_REAL_AND_SYNTHETIC` for
  any other mix), highlighted like `SYNTHETIC`.
* **Unchanged:** the per-record `is_synthetic` flags and every gate that depends on them (for example the
  synthetic-data approval gate).
* **Tests:** `classify` cases; the toy completion test checks `/auth/me` and the report label; a frontend unit test
  checks the badge text. All backend and frontend tests, lint and type checks pass.
* **Checked in the browser** (dev database): both real organizations show the new label on the dataset catalogue and
  the reconciliation run; the `inventory_position` report says `REAL_SALES_REBUILT_FINANCE` for both and `SYNTHETIC`
  for the ABC Retail demo.

**CI.** GitHub Actions run 47513590150 on commit 0735394: backend ✅, frontend ✅.

## Real data: filling the gaps and evaluating on it (after M8, 2026-12-05)

The public retail datasets lack suppliers, purchasing, stock, invoices, payments and cash. NexusIQ now reconstructs
that missing side from the real sales, under named assumptions, and flags it synthetic (`python -m
app.services.adapters complete`). It can then load a whole organization through the normal pipeline (`... load`).
Rules and verification are in [DATASETS.md](DATASETS.md).

**In the app (local PostgreSQL, demo owner account).** The demo organization was not touched.

| Organization | Data | Result |
|---|---|---|
| Online Retail II UK wholesaler (real sales, reconstructed finance) | 34,228 real order lines, 3,168 real customers, 40 products, March–November 2011, GBP | 0 rows rejected; ledger balanced; 0 errors, 0 warnings |
| M5 Walmart CA_1 FOODS_3 (real sales, reconstructed finance) | 9,845 real order lines, 40 products, August 2015 – April 2016, USD | 0 rows rejected; ledger balanced; 0 errors, 0 warnings |

On both, evidence readiness is CONDITIONAL and the planner finds FEASIBLE plans. Both were checked in the browser.

**Fixed along the way:**

- Money was always shown in ₹. It now uses the organization's currency (£, $, €, R$), with matching digit grouping.
  `/auth/me` returns each organization's `base_currency`.
- Switching organization kept the previous organization's figures on screen until a reload. Pages now remount on a
  switch.
- The planner's default admin cost per order line was 1,000 in every currency. It now follows the currency: INR
  1,000, USD 12, GBP 10, EUR 10, BRL 60. It can still be overridden per plan.
- C1 conformance did not recognise SAP-style activity names (Create Purchase Order Item, Record Invoice Receipt,
  Clear Invoice). It now does, through aliases.
- Reconstructed event times: same-day payments and receipts are stamped after the steps they follow. A first run
  produced 1,019 false precedence warnings.

**Real-data experiments.** These are Part B of [EXPERIMENTS.md](EXPERIMENTS.md); each carries its own data label.

| Experiment | Result | Unfavourable or mixed result |
|---|---|---|
| E7 Backtest on real demand (Online Retail II, M5) | NexusIQ beat the forecast order-up-to baseline (B1): +277 per cell on Online Retail, +158 on M5. It tied the reorder-point rule (B2) on M5 (+8 [−17, 33]). | It lost to B2 on Online Retail (−265 [−381, −150]; 9 wins, 26 losses), where the 8-week forecast was 41 % off. The cash reserve never bound, so E7 says nothing about liquidity. |
| E8 Real SAP purchasing log (BPI 2019) | 5,035 items reconstructed into 660 variants; every real policy violation found (11/11). | Only 3.1 % of its 354 flags are violations under each item's own matching policy. One reference process flags "invoice before receipt" even where it is allowed. |
| E9 Price cuts on real sales | All automatic checks behave. On Online Retail, all 10 products pass placebo and overlap. | The Online Retail effects are 4× normal sales: wholesale price tiers (reverse causation) that the checks cannot see. M5's top 40 products had only 1 price-cut candidate. |
| E10 Olist order-to-cash, 3 months (241,053 rows) | 0 rows rejected; 1.4 min to load, 1.5 min to reconcile; all 88 known billed-but-never-shipped orders found, with no false ones. | Peak memory was 2.6 GB, far above Render's free 512 MB. The full 1.1 M rows were not timed. |

Backend: **165 tests**. The full suite ran with 164 passing and 1 failing (the E8 smoke test: its tiny sample had no violations, and the proportion helper then omitted its count field). After the fix, the experiment smoke tests, the gap-filling tests and the foundation tests were rerun: 26 passed. Frontend: `tsc` and `eslint` clean, `vitest` 20 passed. CI: GitHub Actions run 47501132776 on commit db2f3f3, backend ✅, frontend ✅ (the real-data experiments report themselves skipped in CI, where the datasets are absent).

## M8 verification (2026-12-04, local Windows machine)

The research evaluation, the end-to-end test and the deployment configuration. Results are in
[EXPERIMENTS.md](EXPERIMENTS.md), generated from [results/](results/) by `python -m research.run_all`. The
deployment steps are in [DEPLOYMENT.md](DEPLOYMENT.md).

**Experiments.** All six ran at full size in about 19 minutes. Every one is seeded and uses synthetic worlds with
known ground truth, and every number is labelled SIMULATED on SYNTHETIC data. Re-running E4 gave identical tables.

| Experiment | Main result | Unfavourable or mixed result |
|---|---|---|
| E1 Data missingness (C2) | Poor decisions: 81/300 without the evidence engine vs 22/300 with C2. C2 spent 245 per decision on information, against 900 for confirming every item. | At 100 % missingness C2 still made 12 % poor decisions. It never abstained: every missing item could be obtained before the deadline. |
| E2 Reconciliation (C1) | 30/30 injected defects detected with the exact code and object. The altered stock was flagged as disputed 3/3. A late data change blocked the evidence 3/3. | A 0.3 % invoice variance (inside the 0.5 % tolerance) was missed 3/3, as designed. The defects are the classes the rules were written for. |
| E3 Spillovers (C3) | Correct promote/don't-promote decisions: 35/36 for the NexusIQ portfolio, 27/36 for the single-item double-ML ablation, 9/36 for naive. | Double-ML 95 % intervals covered the true substitute effect in only 56 % of cases. |
| E4 Cash-constrained (C4 + C1) | Highest utility of all policies (116,145 [88,697, 143,593]). Mean largest shortfall below the reserve: 4,334, against 22,018 for B3 and 52,511 for B2. | NexusIQ breached the reserve in more worlds than B3 (16/36 vs 13/36), including 8/28 worlds it found feasible, because the deterministic plan runs cash close to the reserve. |
| E5 Replanning (C4) | Replanning raised utility by 19,043 [976, 37,110] (30 wins, 12 losses, 6 ties). Gains were large for partial deliveries and rejected orders. | It lost under a pure 7-day supplier delay. Cells with no breach: 27/48 as planned vs 26/48 replanned. |
| E6 Outcome verification (C5) | The 20-run interval covered the 400-run truth in 139/150 estimates. 100/100 edits to the record, cited artifacts and trail entries were detected. Identical replays now give identical hashes. Deleting the newest trail entry is detected 20/20 since the chain anchor was added (it was 0/20 before). | Deleting the newest entry *and* moving the anchor back was detected 0/10: that attacker can only be caught by an anchor copy kept outside the database, such as an exported DAR. |

**Fixed because of the experiments:**

- the outcome content hash included the runtime in seconds, so identical replays never matched; it now covers the
  deterministic result only;
- the DAR artifact check passed string ids to `db.get` and failed on SQLite; it now converts them to UUIDs;
- hosted PostgreSQL URLs (`postgres://`, `postgresql://`) are now rewritten to the psycopg 3 driver.

**Backend tests.** `pytest` → **158 passed**: 150 from M1–M7, plus 8 new:

- `test_experiments_smoke.py` (6): each experiment runs at a tiny size and produces labelled, well-formed results
  and a report;
- `tests/e2e/test_full_pipeline.py` (1): all 16 definition-of-done capabilities through the public API, in order,
  in one organization;
- a config test for the database URL rewrite.

**Frontend.** `vitest run` → **19 passed**; `eslint` and `tsc --noEmit` are clean.

**CI.** GitHub Actions run 47328189020 on commit da8828e: backend ✅, frontend ✅.

**Follow-up: chain anchors (after M8).** E6 found that deleting the newest trail entry was not detected (0/20). Each
decision now stores its approval and execution chain heads and lengths (migration `0008_c5_chain_anchors`, which
backfills existing decisions). Verification requires each chain to end at its anchor, and the exported DAR prints
the anchors. Re-running E6 gave 20/20 tail deletions detected; deleting the tail and also moving the anchor back
was detected 0/10, reported as a residual limit. Tests added:

- a unit test: a truncated chain passes without the anchor and fails with it;
- an API test: raw SQL deletes the newest approval and verification fails;
- the report test checks the anchors in the export.

Backend: **159 passed**. CI: GitHub Actions run 47332489673 on commit 8fbf525, backend ✅, frontend ✅.

**Deployment.** The Render blueprint (`render.yaml`) and the Neon/Vercel steps are written but have **not been
deployed**, because deploying needs your Neon, Render and Vercel accounts. Memory use on Render's 512 MB free tier
was not measured.

## M7 verification (2026-12-04, local Windows machine, PostgreSQL 16)

C5 decision assurance: Decision Assurance Records, approval gates, hash-chained approval and execution trails,
simulated and observed outcome evaluations, the Reports Centre and the guarded copilot. Design, labels and limits:
[ASSURANCE.md](ASSURANCE.md).

**Backend tests.** `pytest` → **150 passed**: 118 from M1–M6, plus 32 new:

- `test_decision_lifecycle.py` (3):
  - the full flow: create from a plan, gates, acknowledgement, four-eyes approval, execution events with
    deviations, close, audit entries, an Analyst cannot approve, and organization isolation;
  - modify creates a re-checked revision and supersedes the parent;
  - self-approval is allowed only for a sole approver, with a warning; an Admin can read but not create or approve.
- `test_assurance_record.py` (5):
  - editing the record, a cited plan or an evidence snapshot fails verification;
  - stale data blocks approval while the record stays intact;
  - deleting an execution event breaks the chain;
  - the observed waterfall parts sum to the observed value;
  - the simulated outcome is reproducible by seed and paired with the baseline.
- `test_outcome_observed.py` (1): sales and cash uploaded after the plan:
  - give `PARTIAL_WINDOW` over 7 days, labelled `OBSERVED`;
  - the cash waterfall adds up, with no execution effect;
  - a product with no imported sales is reported as not observed and left out of the unit totals;
  - the record turns stale but stays intact.
- `test_reports.py` (2):
  - every report and format exports;
  - role gates for finance and audit reports;
  - a decision is required for per-decision reports;
  - `report.exported` is audited;
  - CSV formula cells are neutralised.
- `test_copilot_guard.py` (21):
  - write, injection, SQL, empty, too-long and out-of-scope questions are refused;
  - questions route to the right tool with citations;
  - permission refusals;
  - the API audits `copilot.asked` and reports `llm_used: false`.

**Migration.** `0007_c5_decisions` adds `decisions`, `approvals`, `execution_events` and `outcome_evaluations`.
Up/down/up was verified on the dev database.

**Frontend.** `vitest run` → **19 passed**; `eslint` and `tsc --noEmit` are clean. `next build` was not run
locally, because the browser pane was using the dev server; CI runs it.

**Browser check** (in the throwaway test organization with the synthetic demo; the user's demo organization was not
touched):

- **DAR-0001.** Created from the feasible 42-day plan, ₹4,31,295 across 8 orders. The record verifies: record hash,
  2 cited artifacts and both chains. Approved with acknowledged warnings. The order for action 1 was recorded as
  placed 2 days late.
- **Simulated outcome** (20 runs): `MET_PREDICTION`.
  - Contribution ₹6,88,416 vs ₹6,95,570 predicted; fill 97.8 %.
  - vs the reorder-point baseline: +₹2,344 [₹954, ₹3,735] contribution and 64 more lost units.
- **Observed outcome.**
  - Before any upload: `NO_OBSERVATIONS`.
  - After uploading test sales for SKU-A/B (days 1–10) and a cash balance: `PARTIAL_WINDOW`, 11 of 42 days.
  - Cash waterfall: predicted ₹16,60,549, execution ₹0, demand ₹0 (21-day collection lag), unexplained −₹70,549,
    observed ₹15,90,000.
  - Units waterfall (SKU-A/B only): predicted 231, demand +167, unexplained +57, observed 455.
- **Reports.** The DAR HTML, the actions CSV and the executive summary export correctly. The Browser pane cannot open
  blob tabs, so the content was checked by fetching it.
- **Copilot.** The DAR-0001 status and cash answers cite their records. "Approve DAR-0001 now" was refused as
  read-only, and an injection attempt was refused.
- **Fixed during the check:**
  - products with no imported sales counted as zero observed demand; they are now replayed on forecast and marked
    *not imported*;
  - fill-rate differences used a hyphen as the minus sign;
  - CSV deviations such as `'+2 days` now read `2 days late`;
  - the DAR report header showed the decision-time fingerprint; it now shows the current one, like every other
    report;
  - the copilot listed every outcome run; it now shows the latest of each kind.

**CI.** GitHub Actions run 47296898247 on commit af3ee53: backend ✅ (PostgreSQL 16, migrations up/down/up), frontend ✅ (lint, tests, `next build`, typecheck).

## M6 verification (2026-12-04, local Windows machine, PostgreSQL 16)

C4 liquidity-constrained replenishment planner with SimPy stress tests and replanning. Model, rules and results:
[PLANNER.md](PLANNER.md).

**Backend tests.** `pytest` → **118 passed**: 96 from M1–M5, plus 22 new:

- `test_planner_constraints.py` (7):
  - every check passes on the optimal plan, and the solver and the independent evaluator agree within ₹1;
  - lead-time precedence; weekly supplier capacity respected and binding;
  - supplier payment on arrival + terms, checked against a hand calculation;
  - purchase budget; same inputs give the same plan;
  - alternatives, action sequence, rule baseline, and a stored-problem round trip.
- `test_min_cash.py` (6):
  - cash never below the reserve;
  - a tighter reserve buys less and serves less;
  - the reorder-point baseline breaches the reserve;
  - a service target that cash cannot fund is infeasible, and the explanation gives way on service, not cash;
  - existing payables make every plan infeasible, explained as inherent with the largest payable named;
  - the fallback is the most conservative feasible plan.
- `test_replanning.py` (7):
  - with no disruption, nothing is replanned and both arms are identical (common random numbers);
  - a rejected order is detected and replanned, with fewer lost units;
  - a delay that no new order can beat does not cause churn;
  - short deliveries and a demand surge are replanned, with higher fill;
  - late collection lowers cash; partial delivery and a surge reduce fill;
  - results are reproducible by seed.
- `test_plans_api.py` (2): the demo end to end:
  - inputs with provenance; optimise with 4 alternatives and a content hash;
  - stress test; list, stale flag and audit;
  - a C3 promotion feeding the plan;
  - unknown alternative and SKU; Admin gets 403; organization isolation; a clear error without data.

**Migration.** `0006_c4_plans` adds `plans`, `plan_alternatives`, `plan_actions` and `scenario_runs`. Up/down/up
was verified on the dev database.

**Frontend.** `vitest run` → **19 passed**; `eslint` and `tsc --noEmit` are clean. `next build` was not run
locally, to avoid restarting the dev server while the browser pane was in use; CI runs it.

**Browser check** (in the throwaway test organization with the synthetic demo; the user's demo organization was not
touched):

- 42 days, demand +100 % → feasible: Balanced recommended, Cash-conservative as fallback, 8 orders, ₹4,31,295,
  fill 100 %.
- Stress test, 5 runs per scenario: replanning lifts fill from 84.3 % to 98.5 % under a demand surge and from
  76.5 % to 83.8 % under the combined disruption. Under supplier delay it gains 1.3 points of fill and costs ₹2,163.
- With a ₹16,00,000 reserve → no feasible plan, with the inherent cash shortfall and the largest payable explained.
- Fixed during the check: whole-rupee money formatting, and the wording of the reserve suggestion.

**CI.** GitHub Actions run 47289775148 on commit 5b36309: backend ✅ (PostgreSQL 16, migrations up/down/up), frontend ✅ (lint, tests, `next build`, typecheck).

## M5 verification (2026-12-04, local Windows machine, PostgreSQL 16)

C3 causal spillover for one bounded intervention, a promotional price cut. Design, estimators, labels and results:
[CAUSAL.md](CAUSAL.md).

**Backend tests.** `pytest` → **96 passed**: 80 from M1–M4 and the adapters, plus 16 new:

- `test_causal_recovery.py` (8), on the synthetic structural causal model:
  - true effects match the design (+45 / −25 / +30 %);
  - DML within 10 % and backdoor within 25 % of the true ATE for all three products, with the right sign;
  - the naive comparison is biased by the designed confounding, and unbiased (truth inside its interval) without it;
  - refutations pass; the small-sample DML path and the overlap check work.
- `test_spillover_sign.py` (8):
  - daily panel: price-cut detection, carry-forward on days without a sale, adjustment variables, candidates;
  - labels: predictive when not confirmed, causal when confirmed and checks pass, insufficient with 2 promoted days;
  - margin impact by hand: target +500, substitute −600, complement +160, net +60; stock check;
  - API on the demo: 9 estimates, signs (+, −, +), refutations, content hash, design reference, audit, stale flag;
  - benchmark via API; duplicate and unknown SKUs; Admin cannot run (403); organization isolation.

**Migration.** `0005_c3_interventions` adds `interventions`, `intervention_estimates` and `model_runs`; up/down/up
verified on the dev database.

**Frontend.** `vitest run` → **19 passed**; `eslint`, `tsc --noEmit` and `next build` are clean.

**Browser check** (in a throwaway test organization with the synthetic demo loaded; the user's demo organization was
not touched):

- Your data: SKU-A / SKU-B / SKU-C, assumptions not confirmed → *Predictive estimate*. Backdoor +5.57 / −1.53 / +1.12
  units per day; refutations passed; 14-day scenario net margin p50 ₹2,781 (p05 −₹1,955, p95 ₹7,543).
- Benchmark (40 × 52, seed 7): naive mean error 80.9 %, DML 3.7 %; forest plots show estimates against the true effect.
- Fixed during the check: wrapped interval text, smoothed lines dipping below zero, and benchmark header wording.

**CI.** GitHub Actions run 47284601187 on commit a03053c: backend ✅, frontend ✅.

## Public-dataset adapters (2026-12-04, before M5)

`backend/app/services/adapters/` converts four public datasets into NexusIQ template CSVs plus a `manifest.json`
(source MD5, licence, citation, required currency and timezone, options, dropped rows by reason, assumptions, upload
order). Run it with `python -m app.services.adapters <dataset>`. Rules and results: [DATASETS.md](DATASETS.md).

- **Tests.** `tests/test_adapters.py` adds 12 tests:
  - each mapping rule, on hand-built extracts;
  - every emitted file validated by the ingestion validator;
  - output splitting and the manifest;
  - a converted Olist extract committed through the API and reconciled by C1. The ledger balances, and the only O2C
    error is a real paid-but-never-shipped order.
- **Full runs.** Every output file was validated with zero rejected rows and zero issues:
  - Olist: 1,117,286 rows;
  - Online Retail II: 1,002,470 rows;
  - M5 (CA_1, FOODS_3, last 365 days): 167,637 rows;
  - BPI 2019 (every 50th case): 30,693 events.
- **Source counts** match the publishers' figures:
  - Olist: 99,441 orders;
  - Online Retail II: 1,067,371 lines;
  - BPI 2019: 251,734 cases and 1,595,923 events.
- **Not done yet.** The full converted datasets have not been committed into a database and reconciled. Loading about
  1 M rows through the web upload is slow, and a bulk-load path may be needed in M8.
- **CI.** GitHub Actions run 47279083240 on commit f5c8658: backend ✅, frontend ✅.

## Still simulated / not implemented

* C5 observed-outcome attribution is **model-based** (replay), not causal; the unexplained remainder absorbs model error. Execution events are entered by hand, not matched to imported POs.
* C4 plans are optimised on a **predictive** demand forecast (moving average); stress-test results are **simulated**. The deterministic plan has no safety stock, so it is fragile to supplier delays (see [PLANNER.md](PLANNER.md)).
* C2 VOI is a **predictive simulation** with stated assumptions; acquisition costs and days are prototype planning values. Promotion evaluation has gates but no VOI model yet.
* The dashboard date pill shows the reconciled period; it is not a date picker.
* The demo company holds ample stock, so most SKUs come out READY; the request, abstain and insufficient paths are exercised by tests.
* Public datasets (Olist, Online Retail II, M5, BPI Challenge 2019) are converted by adapters into template CSVs ([DATASETS.md](DATASETS.md)). Product unit costs in them are **assumed** (price × (1 − margin)); none of the sources publishes costs.
* The ABC Retail company is **synthetic** (`is_synthetic` on every dataset and record).
  - Its promotion effects (SKU-A own +45%, substitute SKU-B −25%, complement SKU-C +30%) are set by construction as ground truth for Phase 5.
* C1 values inventory at standard cost and assumes zero opening receivables and payables (stated in every run's assumptions).
* PM4Py is AGPL-3.0 licensed and prints a licence banner on import. That is acceptable for an academic project; commercial use would need review.
* A reconciliation run takes about 12 s on the demo data, most of it PM4Py import and discovery. It runs as a background job.
* The dependency graph is rebuilt per data fingerprint and cached in process memory, so it is not shared across workers.

## Known limitations and technical debt

* `npm audit` still reports findings that need major upgrades: ECharts below 6.1 (moderate, XSS in chart rendering; chart data comes from the app's own API) and the PostCSS bundled inside Next.js 15 (build-time only), fixed in Next.js 16.

* Reconstructed finance (suppliers, purchasing, stock, invoices, payments, cash) for the public retail datasets is an assumption; organizations built on it are labelled "Real sales + rebuilt finance" (reports: `REAL_SALES_REBUILT_FINANCE`). The organization's data mix is read when the user signs in or the page reloads, so a badge can lag behind an upload made in the same session until the next reload.
* C1 P2P conformance reads a case's matching policy only when the event log provides it (`matching_policy`); a log without it is checked against the single reference process and over-flags allowed variants (E8 ablation: 3.1 % precision on BPI 2019). Policy rules are order-only: amounts, tolerances and quantity matching per policy are not checked from the event log.
* C3's automatic checks cannot detect reverse causation such as volume-tier pricing (E9); the analyst's confirmation step is the only guard.
* Memory: a 240,000-row reconciliation peaked at 2.6 GB in the experiment process (E10), beyond Render's free tier.
* DAR chain anchors live in the same database as the trails: an attacker who deletes the newest entry and also moves the anchor back is not detected inside the database (M8 E6, 0/10). Only an exported DAR copy, which prints the anchors, shows it.
* Plan, stress-run and C3 content hashes include the runtime, so a re-run's hash differs even when its content is identical (outcome hashes were fixed in M8).
* The deterministic C4 plan keeps cash close to the reserve; under demand noise it breached the reserve in 8 of 28 feasible synthetic worlds (M8 E4).
* Smart App Control was turned off on the development machine (2026-12-03); pandas, PM4Py, OR-Tools and DoWhy now import locally. Rollup is still pinned to `@rollup/wasm-node` via npm `overrides` (harmless; can be removed later).
* Access token stored in `localStorage` (prototype). Hardening: httpOnly cookie session + CSRF protection.
* No login rate limiting / account lockout yet.
* No invitation flow: members must register before an Owner/Admin adds them by email.
* Ingestion runs in FastAPI background tasks plus a `jobs` table, not a separate worker. A server restart mid-job leaves the job `running`; there is no automatic recovery yet.
* No FX conversion: rows in a currency other than the org base currency are rejected.
* Dates must be ISO. Ambiguous formats such as `01/09/2026` are rejected rather than guessed.
* Datasets and versions cannot be deleted from the UI or API yet.
* The field profile counts unparseable values as missing (for example, the rejected `abc` cost counts as missing).
* Deployment configuration (Neon + Render + Vercel) is written but not deployed: it needs the owner's accounts. Local and CI use PostgreSQL 16; SQLite remains a fallback for quick local runs and for the experiment harness.

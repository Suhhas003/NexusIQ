# NexusIQ — Implementation Plan (Phase 0)

*Prepared 2026-12-03. This plan maps the three source documents to code. It does not claim anything is implemented; see [PROGRESS.md](PROGRESS.md) for verified status.*

Sources: **[DOC]** NexusIQ_Project_Documentation_Upgraded.pdf (v2.0, authoritative scope) · **[DOS]** NexusIQ_Research_Dossier_FIXED_2026-12-03.pdf (research direction) · **[BRF]** NexusIQ_AI_Build_Brief.pdf (implementation workflow).

---

## 1. Existing repository assessment

Inspected `E:\Nexus iq` on 2026-12-03:

| Item | Finding |
|---|---|
| Files | **Empty directory.** No source code, no git repository, no migrations, no tests. |
| Git | Not a repository. Global git identity is configured. `gh` CLI not installed. |
| Toolchain | Python 3.14.7, Node 24.21, npm 11.19, git 2.56. No Docker, no local PostgreSQL. |
| Wheels | All research libraries (pm4py, dowhy, econml, ortools, simpy, xgboost, networkx) install on Python 3.14. |
| Environment | Windows Application Control blocks executables in `%TEMP%`; venvs must live on `E:`. |

Conclusion: greenfield build. Nothing to preserve or migrate.

## 2. Conflicts found between documents and resolutions

| # | Conflict | Resolution |
|---|---|---|
| C1 | [BRF] names `NexusIQ_Project_Documentation.pdf` (v1) and a two-document set. | Superseded by master instruction; v2.0 Upgraded doc is used. |
| C2 | Inventory rule: [BRF] "opening + receipts − issues − adjustments"; master "± adjustments". | Adjustments are **signed** quantities: `closing = opening + receipts − issues + Σ signed_adjustments`. |
| C3 | Baselines: [DOC]/[BRF] list B0–B3; [DOS] adds B4 "process-only policy". | Implement B0–B3 as required and B4 as an extra baseline (it isolates Contribution 1). |
| C4 | Four evidence outcomes (proceed / request / alternatives / abstain) vs status vocabulary READY / CONDITIONAL / INSUFFICIENT ([DOC] §5.4). | Both are stored: `readiness_status` ∈ {READY, CONDITIONAL, INSUFFICIENT} and `recommended_action` ∈ {PROCEED, REQUEST_INFORMATION, CONSERVATIVE_ALTERNATIVES, ABSTAIN}. READY→PROCEED; CONDITIONAL→CONSERVATIVE_ALTERNATIVES or REQUEST_INFORMATION (VOI decides); INSUFFICIENT→REQUEST_INFORMATION or ABSTAIN (VOI/gates decide). |
| C5 | PostgreSQL required, but no local Postgres/Docker. | Code targets PostgreSQL (psycopg3). Local unit tests may use SQLite; **CI runs the suite against a real PostgreSQL 16 service**; deployment uses Neon/Supabase. Portable column types only (no Postgres-only features in migrations). |
| C6 | Auth: "adapt to selected auth provider". | Self-contained JWT (HS256) + bcrypt in FastAPI; no third-party IdP. Supabase Auth can replace it later behind the same dependency. |
| C7 | Causal use case: [DOC] suggests price/promotion *or* supplier intervention; flagship is replenishment under liquidity. | **Selected bounded intervention: promotional price cut on a target SKU** with one substitute (cannibalisation) and one complement, sharing inventory. Its estimated demand effects feed the replenishment planner (flagship decision). |
| C8 | LLM: Ollama local, but cloud backend cannot reach it. | Copilot uses a tool-router that works **without** an LLM (deterministic intent routing); Ollama is optional for phrasing only. Documented non-LLM fallback per [DOC] §11.3. |

## 3. Architecture

```
Next.js (App Router, TS, Tailwind, ECharts)
   │  typed fetch client (JWT bearer + X-Org-Id)
   ▼
FastAPI  /api/v1/*   ── auth & org-scope dependency ── RBAC permission check
   │
   ├── ingestion   (parse, map, validate, profile, version)        → datasets, rows, lineage
   ├── process     (event ordering, case reconstruction, PM4Py)     → process_events, cases
   ├── ledger      (journals, postings, roll-forwards, reconcile)   → journal_entries, postings, exceptions
   ├── graph       (NetworkX business graph from DB, impact paths)
   ├── evidence    (decision requirements, gates, VOI, abstention)  → evidence_snapshots
   ├── causal      (synthetic SCM, DoWhy/EconML estimators)          → intervention_estimates, model_runs
   ├── planner     (OR-Tools CP-SAT plan, SimPy stress, replanning) → plan_alternatives, plan_actions, scenario_runs
   ├── decisions   (DAR, approvals, execution, outcomes)            → decisions, approvals, execution_events, outcomes
   ├── copilot     (intent router over typed read-only tools)
   └── audit       (append-only audit log)
   ▼
PostgreSQL (Neon/Supabase) via SQLAlchemy 2 + Alembic
```

Service-boundary rules are taken verbatim from [BRF] §10 and enforced by module layout: each service is a package under `backend/app/services/` and may only write its own tables.

## 4. Data model (ERD summary) and migrations

Migrations are managed by Alembic, one revision per phase.

| Phase | Tables |
|---|---|
| 1 | `organizations`, `users`, `memberships(role)`, `audit_logs` |
| 2 | `datasets`, `dataset_versions`, `schema_mappings`, `data_quality_issues`, `data_lineage`, `raw_rows` (source values preserved), `suppliers`, `customers`, `products`, `warehouses`, `purchase_orders`, `purchase_order_lines`, `goods_receipts`, `sales_orders`, `sales_order_lines`, `fulfilments`, `invoices`, `payments`, `process_events`, `jobs` |
| 3 | `accounts`, `journal_entries`, `ledger_postings`, `inventory_movements`, `reconciliation_runs`, `reconciliation_exceptions` |
| 4 | `decision_requests`, `evidence_snapshots`, `evidence_items` |
| 5 | `model_runs`, `interventions`, `intervention_estimates` |
| 6 | `plan_alternatives`, `plan_actions`, `constraint_results`, `scenario_runs` |
| 7 | `approvals`, `execution_events`, `outcome_evaluations` |

Key relationships: every business table carries `organization_id` (tenant key, indexed) and `dataset_version_id` (lineage). `process_events.business_object_type/id` link events to P2P/O2C objects; `journal_entries.source_object_type/id` link postings to the event that caused them — this pair is the process→finance trace edge used by Contribution 1. Decision tables reference an immutable `evidence_snapshot` (JSON payload + content hash).

Conventions: money stored as `Numeric(18,4)` with explicit `currency` (ISO-4217); quantities `Numeric(18,4)` with `unit`; timestamps timezone-aware UTC; rounding policy ROUND_HALF_EVEN at 2 dp for presentation only.

## 5. Requirement-to-code traceability matrix

| Requirement | Backend service / module | DB entities | API | Frontend screen | Tests |
|---|---|---|---|---|---|
| Auth, orgs, RBAC, isolation | `app/core/security.py`, `app/api/deps.py`, `services/orgs` | organizations, users, memberships, audit_logs | `/auth/*`, `/organizations/*`, `/audit-logs` | Login, Register, Onboarding, Settings | `test_auth.py`, `test_org_isolation.py` |
| Data Hub ingestion | `services/ingestion` | datasets, dataset_versions, schema_mappings, raw_rows, data_quality_issues, data_lineage | `/datasets/upload`, `/datasets`, `/datasets/{id}/versions` | Data Hub, Dataset Catalogue | `test_ingestion.py` |
| **C1** Process-finance graph | `services/process`, `services/ledger`, `services/graph` | process_events, journal_entries, ledger_postings, inventory_movements, reconciliation_* | `/processes/overview`, `/finance/reconcile`, `/graph/impact` | Process & Finance Explorer, Dependency Graph | `test_ledger_invariants.py`, `test_process_reconstruction.py`, `test_graph_trace.py` |
| **C2** Evidence + VOI | `services/evidence` (`requirements.py`, `gates.py`, `voi.py`) | decision_requests, evidence_snapshots, evidence_items | `/decision-readiness/{type}`, `/information/voi` | Decision Evidence Readiness | `test_evidence_gates.py`, `test_voi.py` |
| **C3** Causal spillover | `services/causal` (`scm.py` synthetic ground truth, `estimators.py` DoWhy/EconML, `spillover.py`) | interventions, intervention_estimates, model_runs | `/interventions/estimate` | Intervention Workbench | `test_causal_recovery.py` (ATE error vs ground truth), `test_spillover_sign.py` |
| **C4** Robust planner | `services/planner` (`cpsat.py`, `simulate.py`, `replan.py`) | plan_alternatives, plan_actions, constraint_results, scenario_runs | `/plans/optimize`, `/plans/simulate` | Planner & Scenario Simulator | `test_planner_constraints.py`, `test_min_cash.py`, `test_replanning.py` |
| **C5** Provenance & verification | `services/decisions` | decisions, approvals, execution_events, outcome_evaluations | `/decisions`, `/decisions/{id}/approve`, `/decisions/{id}/outcomes`, `/decisions/{id}/assurance` | Decision Assurance Records, Approval & Execution, Outcome Evaluation | `test_decision_lifecycle.py`, `test_assurance_record.py` |
| Dashboard / KPIs | `services/kpi` (reads ledger + process) | — | `/dashboard/overview`, `/dashboard/report` | Executive Overview | `test_kpi.py` |
| Reports | `services/reports` | — | `/reports/*` (CSV/JSON/HTML export) | Reports Centre | `test_reports.py` |
| Copilot (guarded) | `services/copilot` (router over read-only typed tools) | audit_logs | `/copilot/ask` | AI Executive Copilot | `test_copilot_guard.py` (no SQL, no writes) |
| Research evaluation | `research/experiments/*.py` (E1–E6, baselines B0–B4, ablations) | — | — | Outcome Evaluation (results view) | `test_experiments_smoke.py` |
| Health | `api/routes/health.py` | — | `/health` | — | `test_health.py` |

## 6. API contract conventions

* Versioned prefix `/api/v1`. OpenAPI at `/docs`.
* Auth: `Authorization: Bearer <jwt>`; tenant: `X-Org-Id: <uuid>` (membership verified server-side on every request).
* Error envelope: `{"error": {"code": "...", "message": "...", "details": ..., "trace_id": "..."}}`.
* Analytical responses: `{status, result, assumptions[], warnings[], constraints[], model_version, trace_id}`.
* Lists: `?limit=&offset=` → `{items, total, limit, offset}`.
* Long jobs (imports, simulations): `202 {job_id}` + `GET /jobs/{id}`.

## 7. Frontend screen map

`/login` · `/register` · `/onboarding` (create/select org) · `/app` shell with sidebar grouped by pipeline:

1. **Pipeline**: Executive Overview (`/app`), Decision Evidence Readiness, Intervention Workbench, Planner & Simulator, Decision Assurance Records, Approval & Execution, Outcome Evaluation
2. **State**: Business Data Hub, Dataset Catalogue, Process & Finance Explorer, Dependency Graph
3. **Support**: Reports Centre, AI Copilot, Settings (users, org, system)

Screens not yet backed by a working API show an explicit "Not implemented yet — scheduled for Phase N" state; no placeholder numbers.

## 8. Algorithm strategy

* **C1** Deterministic event ordering key `(timestamp, activity_rank, event_id)`. Posting rules map events → balanced journals (e.g. Goods Receipt: Dr Inventory / Cr GRNI; Supplier Invoice: Dr GRNI / Cr AP; Payment: Dr AP / Cr Cash; Fulfilment: Dr COGS / Cr Inventory; Sales Invoice: Dr AR / Cr Revenue; Collection: Dr Cash / Cr AR). Validators: per-entry balance, inventory roll-forward per SKU, cash roll-forward, three-way match PO/GR/Invoice, unmatched → exception. PM4Py for variants/DFG; NetworkX `MultiDiGraph` with typed edges (`created`, `received`, `consumed`, `fulfilled`, `invoiced`, `paid`, `posted_to`, `depends_on`).
* **C2** Decision-type requirement registry (e.g. `inventory_replenishment` requires lead_time, payment_terms, on_hand, demand_history ≥ N weeks, cash_balance, min_cash, supplier_capacity). Hard gates first, then completeness/freshness/consistency/provenance metrics. VOI by Monte Carlo: sample unknown variable from prior, compute optimal action utility with/without perfect info: `VOI = E_x[max_a U(a,x)] − max_a E_x[U(a,x)] − C(x)`.
* **C3** Synthetic structural causal model with known effects (own-price elasticity, cross-elasticity to substitute, complement lift) and confounders (seasonality, store traffic, prior-week demand driving promotion assignment). Estimators: naive difference (non-causal baseline), regression adjustment via DoWhy backdoor, EconML LinearDML. Report ATE, CI, assumptions, refutation (placebo / random common cause). Spillover: estimate effect on substitute and complement outcomes separately; propagate to inventory/cash via graph.
* **C4** CP-SAT over horizon T: integer order quantities per SKU/supplier/period, allocation, binary action selection; constraints: cash_t ≥ min_cash, inventory balance, supplier capacity & lead times, budget, payment due dates, service level; objective = contribution − procurement − holding − shortage − penalty. SimPy replays the plan with stochastic delay/partial shipment/late collection/demand shock (seeded); infeasibility triggers re-solve from the realised state; fallback plan = most conservative feasible alternative.
* **C5** Decision record composes immutable snapshot hashes of every upstream artifact; approvals append-only; outcomes tagged SIMULATED/OBSERVED; evaluation compares predicted vs realised with matched-simulation baseline; causal-attribution caveat always rendered.

## 9. Testing strategy

* Unit: invariants, gates, VOI, estimators (ATE error bound vs ground truth), CP-SAT constraint satisfaction, replanning.
* Integration: FastAPI TestClient against SQLite locally and PostgreSQL in CI.
* Frontend: Vitest + Testing Library for API client and key components; `next build` in CI.
* E2E: scripted API flow (`tests/e2e/test_full_pipeline.py`) covering the 16-step definition of done; Postman collection exported from OpenAPI.
* Research: `research/run_all.py` with fixed seeds, writes result tables to `research/results/` — numbers reported only from these runs.

## 10. Milestones

| M | Content | Exit criteria |
|---|---|---|
| M1 | Foundation: FastAPI, DB, Alembic, auth, orgs, RBAC, audit, health, Next.js shell + auth screens, CI | Tests green locally; CI config committed |
| M2 | Ingestion + P2P/O2C entities + seeded synthetic demo company | Upload CSV/XLSX → mapped, validated, versioned; row-level report |
| M3 | Process reconstruction, ledger, reconciliation, graph | Invariant tests; Explorer + Graph screens on live API |
| M4 | Evidence engine + VOI | Controlled proceed/request/alternatives/abstain tests |
| M5 | Causal intervention (synthetic SCM + DoWhy/EconML) | ATE error vs ground truth reported from tests |
| M6 | Planner + SimPy + replanning | Feasible plans or infeasibility explanation; disruption tests |
| M7 | Decision records, approvals, outcomes, copilot, reports | Full DAR from API and UI |
| M8 | Experiments E1–E6, baselines, ablations, E2E, deployment docs | Reproducible result tables |

## 11. Assumptions, limitations, dependencies

* A1: Single currency per organization (default INR, configurable); multi-currency conversion out of scope for MVP.
* A2: Periodic (daily) planning buckets; horizon ≤ 8 weeks for CP-SAT tractability.
* A3: BPI 2019/2017 logs are not redistributed in the repo (size, licence); a download script and an importer are provided. Synthetic data is always flagged `is_synthetic=true`.
* A4: Causal estimates on real uploaded data are labelled CAUSAL_ESTIMATE only when the user-confirmed DAG satisfies the backdoor criterion with measured confounders; otherwise PREDICTIVE_ESTIMATE / SCENARIO_ONLY.
* L1: No real ERP integration, no automatic execution of purchases/payments (by design, [DOC] §9.2).
* D1: Deployment needs user-provided Neon/Supabase, Render and Vercel accounts; Ollama optional and local only.

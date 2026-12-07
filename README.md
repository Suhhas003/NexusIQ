# NexusIQ

**Predict. Simulate. Decide. Verify.**

An evidence-aware, causally informed and execution-robust business decision orchestration platform for SME retail and wholesale operations (Procure-to-Pay and Order-to-Cash). Bachelor of Engineering major project.

NexusIQ is built around five research contributions that run as one pipeline:

1. **Financially Reconciled Business Process Graph** — operational events linked to balanced ledger postings, inventory and cash roll-forwards.
2. **Decision-Specific Evidence & Information Acquisition** — readiness gates, value of information, proceed / request information / conservative alternatives / abstain.
3. **Causal Spillover-Aware Intervention Portfolio** — one bounded intervention (promotional price cut with substitute and complement effects), evaluated against synthetic ground truth.
4. **Liquidity-Constrained, Execution-Robust Planner** — OR-Tools CP-SAT action sequences, SimPy disruption tests, replanning.
5. **Decision Provenance & Outcome Verification** — Decision Assurance Records with approvals, execution and outcome evaluation.

> **Status:** All eight milestones are complete: foundation, Business Data Hub (CSV/XLSX ingestion, validation, versioning, synthetic ABC Retail demo), **C1** (double-entry ledger, stock/cash roll-forwards, three-way and order-to-cash matching, PM4Py process reconstruction with policy-aware P2P conformance, NetworkX dependency graph; see [docs/RECONCILIATION.md](docs/RECONCILIATION.md)), and **C2** (decision-specific evidence gates with provenance, Monte Carlo value of information, proceed / request / alternatives / abstain, hashed snapshots; see [docs/EVIDENCE.md](docs/EVIDENCE.md)). **C3** estimates the effect of a promotional price cut on the product, its substitute and its complement (DoWhy backdoor and EconML double ML, refutation tests, causal vs predictive labels, margin and stock scenario), validated against a synthetic ground-truth benchmark; see [docs/CAUSAL.md](docs/CAUSAL.md). **C4** builds liquidity-constrained replenishment plans with OR-Tools CP-SAT (minimum cash, supplier lead time, capacity and payment terms, service level), compares them with a reorder-point baseline, explains infeasibility, and stress-tests them in SimPy with replanning; see [docs/PLANNER.md](docs/PLANNER.md). **C5** turns a plan into a decision with a Decision Assurance Record whose approval and execution trails are hash-chained and anchored, approval gates (four-eyes, evidence, data currency, stress), execution tracking, and simulated and observed outcome evaluations with a matched baseline; a Reports Centre exports HTML/CSV/JSON, and a guarded, read-only copilot answers from stored records without a language model; see [docs/ASSURANCE.md](docs/ASSURANCE.md). **Research evaluation (M8):** experiments E1–E6 against baselines B0–B4 with one ablation per contribution, all seeded simulations on synthetic worlds with known ground truth, reproducible with `python -m research.run_all`; results are in [docs/EXPERIMENTS.md](docs/EXPERIMENTS.md). **Real data:** the retail datasets' missing side (suppliers, purchasing, stock, invoices, payments, cash) is reconstructed from their real sales under stated assumptions and flagged synthetic (`python -m app.services.adapters complete`); such organizations are labelled "Real sales + rebuilt finance", so a whole organization of real sales can be loaded and run end to end (`... load`); experiments E7–E10 evaluate NexusIQ on the real datasets. An end-to-end API test walks all 16 definition-of-done steps. Deployment (Neon + Render + Vercel) is described in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). The UI uses the design system in [docs/DESIGN.md](docs/DESIGN.md). Public datasets (Olist, Online Retail II, M5, BPI Challenge 2019) are converted into upload-ready template files by adapters; see [docs/DATASETS.md](docs/DATASETS.md). New team members start with [docs/BEGINNERS_GUIDE.md](docs/BEGINNERS_GUIDE.md) (the ideas from zero), then [docs/TEAM_GUIDE.md](docs/TEAM_GUIDE.md) (setup, code map, workflow) and [docs/TEAM_TASKS.md](docs/TEAM_TASKS.md) (who owns what). See [docs/PROGRESS.md](docs/PROGRESS.md) for exactly what works and what does not yet. The plan and traceability matrix are in [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md).

## Repository layout

```
backend/    FastAPI + SQLAlchemy + Alembic (Python 3.12)
frontend/   Next.js 15 + React 19 + TypeScript + Tailwind CSS + ECharts
backend/research/  M8 experiments E1–E6, baselines and ablations (python -m research.run_all)
docs/       Implementation plan, progress checklist, data templates, experiment results, deployment guide
.github/    CI (backend tests on PostgreSQL 16; frontend lint, tests, build)
```

## Local setup

Prerequisites: Python 3.12, Node 20+, PostgreSQL 16 (create a `nexusiq` role plus `nexusiq` and `nexusiq_test` databases, and put both URLs in `backend/.env`; SQLite works as a fallback).

### Backend

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy ..\.env.example .env        # then set JWT_SECRET, DATABASE_URL and TEST_DATABASE_URL
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

API docs: http://localhost:8000/docs · Health: http://localhost:8000/health

To try the app with data, create an INR organization and click **Load ABC Retail demo** in the Business Data Hub (or `POST /api/v1/demo/abc-retail`). This loads a **synthetic** company through the real ingestion pipeline.

Tests use `TEST_DATABASE_URL` (env var or `backend/.env`; must differ from `DATABASE_URL` because rows are wiped), otherwise a temporary SQLite file:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

### Frontend

```powershell
cd frontend
npm install
npm run dev        # http://localhost:3000
npm test           # Vitest
npm run build
```

Set `NEXT_PUBLIC_API_BASE_URL` in `frontend/.env.local` if the API is not on `http://localhost:8000`.

## API (implemented so far)

| Method | Route | Permission |
|---|---|---|
| GET | `/health` | public |
| POST | `/api/v1/auth/register`, `/api/v1/auth/login` | public |
| GET | `/api/v1/auth/me` | authenticated |
| POST/GET | `/api/v1/organizations` | authenticated |
| GET/PATCH | `/api/v1/organizations/{id}` | `org:read` / `settings:manage` |
| GET/POST | `/api/v1/organizations/{id}/members` | `org:read` / `org:manage_members` |
| PATCH/DELETE | `/api/v1/organizations/{id}/members/{user_id}` | `org:manage_members` |
| GET | `/api/v1/audit-logs` | `audit:read` |
| GET | `/api/v1/datasets/templates`, `/api/v1/datasets/templates/{kind}.csv` | `data:read` |
| POST | `/api/v1/datasets/upload` (multipart: `file`, `kind`, optional `dataset_id` / `dataset_name` / `description`) | `data:upload` |
| GET | `/api/v1/datasets`, `/api/v1/datasets/{id}` | `data:read` |
| GET | `/api/v1/datasets/versions/{id}`, `…/rows?status=`, `…/issues?severity=&code=` | `data:read` |
| PUT | `/api/v1/datasets/versions/{id}/mapping` | `data:upload` |
| POST | `/api/v1/datasets/versions/{id}/commit` → 202 job | `data:upload` |
| GET | `/api/v1/jobs/{id}` | `data:read` |
| GET | `/api/v1/entities`, `/api/v1/entities/{entity}` | `data:read` |
| POST | `/api/v1/demo/abc-retail?seed=` → 202 job (synthetic) | `data:upload` |
| POST | `/api/v1/demo/abc-retail/reset` (deletes synthetic data only) | `settings:manage` |
| POST | `/api/v1/reconciliation/runs` → 202 job | `finance:reconcile` |
| GET | `/api/v1/reconciliation/runs`, `…/latest`, `…/{id}`, `…/{id}/exceptions?check=&severity=&code=` | `finance:read` |
| GET | `/api/v1/ledger/accounts`, `/api/v1/ledger/trial-balance?as_of=`, `/api/v1/ledger/entries?account=&source_key=` | `finance:read` |
| GET | `/api/v1/overview/kpis` | `finance:read` |
| GET | `/api/v1/processes/overview`, `/api/v1/processes/cases/{case_id}` | `data:read` |
| GET | `/api/v1/graph/summary`, `/graph/nodes?q=`, `/graph/neighborhood?node=&depth=`, `/graph/impact?node=&depth=` | `data:read` |
| GET | `/api/v1/decision-readiness/types`, `/api/v1/decision-readiness/{type}?sku=&as_of=` (not saved) | `decision:read` |
| POST | `/api/v1/information/voi` (not saved) | `decision:read` |
| POST/GET | `/api/v1/decision-requests`, GET `/api/v1/decision-requests/{id}` | `decision:create` / `decision:read` |
| POST | `/api/v1/decision-requests/{id}/evaluate`, `…/{id}/submissions` | `decision:create` |
| GET | `/api/v1/interventions/candidates?threshold=` | `decision:read` |
| POST | `/api/v1/interventions/estimate`, `/api/v1/interventions/benchmark` → 202 job | `decision:create` |
| GET | `/api/v1/interventions`, `/api/v1/interventions/{id}` | `decision:read` |
| GET | `/api/v1/plans/options`, `/api/v1/plans/inputs?horizon_days=&demand_uplift=&min_cash=` (not saved) | `decision:read` |
| POST | `/api/v1/plans/optimize`, `/api/v1/plans/{id}/simulate` → 202 job | `decision:create` |
| GET | `/api/v1/plans`, `/api/v1/plans/{id}` | `decision:read` |
| POST/GET | `/api/v1/decisions` (`?status=`), GET `/api/v1/decisions/{id}`, `…/{id}/assurance` | `decision:create` / `decision:read` |
| POST | `/api/v1/decisions/{id}/approve`, `…/reject`, `…/modify`, `…/close` | `decision:approve` |
| POST | `/api/v1/decisions/{id}/execution`, `…/outcomes` → 202 job | `decision:create` |
| GET | `/api/v1/decisions/{id}/outcomes` | `decision:read` |
| GET | `/api/v1/reports`, `/api/v1/reports/{key}?format=&decision_id=` | `report:export` (+ `finance:read` / `audit:read` for some) |
| GET/POST | `/api/v1/copilot/tools`, `/api/v1/copilot/ask` (read-only, no LLM) | `decision:read` |

Templates, value rules and issue codes: [docs/DATA_TEMPLATES.md](docs/DATA_TEMPLATES.md).

Organization-scoped routes require `Authorization: Bearer <token>` and `X-Org-Id: <organization id>`; membership is checked in the database on every request.

## Roles

Owner/CEO, Admin, Finance Manager, Operations Manager, Analyst — permission matrix in [backend/app/core/rbac.py](backend/app/core/rbac.py). Admin manages the workspace but is not a decision-approval authority.

## Principles

* All numbers come from deterministic backend services; the LLM copilot only explains verified outputs.
* Predictive, causal and simulated estimates are labelled separately. Synthetic data is always flagged.
* No automatic execution of real purchases, payments or journal postings.

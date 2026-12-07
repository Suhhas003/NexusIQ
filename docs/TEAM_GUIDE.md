# NexusIQ team guide

New to the project or to business software? Read [BEGINNERS_GUIDE.md](BEGINNERS_GUIDE.md) first: it explains
the business ideas and each part from zero.

This guide is for the five people working on NexusIQ. It explains how to run the project, what each part does and
where its code is, how to make a change, and who owns what. The task split is in [TEAM_TASKS.md](TEAM_TASKS.md).

## 1. What NexusIQ is, in one paragraph

NexusIQ helps a small business make purchasing and pricing decisions it can defend. It reads the company's records
(products, customers, sales, purchases, deliveries, invoices, payments, stock, cash), checks that they agree with each
other, works out what evidence a decision still needs, estimates the effect of a price cut, builds a purchase plan
that keeps enough cash, and records every decision with a tamper-evident trail. Each of these is one of the five
contributions, C1 to C5.

| Part | Name | One-line purpose |
|---|---|---|
| C1 | Process-finance reconciliation | Post every record to a double-entry ledger and find where the books, stock and process disagree |
| C2 | Evidence and value of information | Decide whether there is enough evidence to decide now, and which missing item is worth getting |
| C3 | Causal spillover | Estimate what a price cut does to the product, its substitute and its complement |
| C4 | Liquidity-safe planner | Build a purchase plan that meets demand without letting cash fall below a reserve |
| C5 | Decision provenance | Approve, execute and evaluate a decision, with a hash-chained record of every step |

Everything else (login, organizations, data upload, reports, copilot) is shared platform.

## 2. Where things are

```
backend/                 FastAPI API (Python 3.12)
  app/api/routes/        HTTP endpoints, one file per area
  app/services/          the real logic (see the table below)
  app/models/            database tables (SQLAlchemy)
  alembic/versions/      database migrations, numbered 0001-0009
  research/              experiments E1-E10 (python -m research.run_all)
  tests/                 pytest tests
frontend/                Next.js 15 web app (TypeScript, Tailwind)
  src/app/app/<page>/    one folder per screen
  src/components/        shared UI pieces
  src/lib/api.ts         every API call and its types
docs/                    design documents, results and progress log
data/                    public datasets (not in git; see docs/DATASETS.md)
```

| Part | Backend logic | API routes | Screens (`frontend/src/app/app/`) | Tests (`backend/tests/`) | Design doc | Experiments |
|---|---|---|---|---|---|---|
| C1 | `services/c1/` (ledger, reconcile, process, graph) | `reconciliation.py`, `processes.py`, `entities.py` | `explorer/`, `graph/` | `test_c1_*.py`, `test_real_data_completion.py` | [RECONCILIATION.md](RECONCILIATION.md) | E2, E8, E10 |
| C2 | `services/c2/` (requirements, gates, voi, engine) | `evidence.py` | `evidence/` | `test_c2_*.py` | [EVIDENCE.md](EVIDENCE.md) | E1 |
| C3 | `services/causal/` (panel, estimators, spillover, scm) | `interventions.py` | `interventions/` | `test_causal_recovery.py`, `test_spillover_sign.py` | [CAUSAL.md](CAUSAL.md) | E3, E9 |
| C4 | `services/planner/` (problem, cpsat, simulate, evaluate) | `plans.py` | `planner/` | `test_planner_constraints.py`, `test_min_cash.py`, `test_replanning.py`, `test_plans_api.py` | [PLANNER.md](PLANNER.md) | E4, E5, E7 |
| C5 | `services/decisions/` (gates, record, execution, outcomes), `services/reports/`, `services/copilot/` | `decisions.py`, `reports.py`, `copilot.py` | `decisions/`, `approvals/`, `outcomes/`, `reports/`, `copilot/` | `test_decision_lifecycle.py`, `test_assurance_record.py`, `test_outcome_observed.py`, `test_reports.py`, `test_copilot_guard.py` | [ASSURANCE.md](ASSURANCE.md) | E6 |
| Platform | `services/ingestion/`, `services/adapters/`, `services/synthetic/`, `core/` | `auth.py`, `organizations.py`, `datasets.py`, `jobs.py`, `demo.py` | `data-hub/`, `datasets/`, `settings/` | `test_foundation.py`, `test_ingestion.py`, `test_adapters.py` | [DATA_TEMPLATES.md](DATA_TEMPLATES.md), [DATASETS.md](DATASETS.md) | |

Start by reading your part's design doc, then its tests: the tests show what the code is supposed to do, with small
examples.

## 3. Run it on your laptop

You need Python 3.12, Node 20 or newer, and Git. PostgreSQL is optional: SQLite works for local development and the
tests use a temporary SQLite file when no test database is set.

```powershell
git clone https://github.com/Suhhas003/NexusIQ.git
cd NexusIQ
```

**Backend** (first terminal):

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy ..\.env.example .env
```

Open `backend\.env` and set `JWT_SECRET` to a random value
(`.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"`). Leave `DATABASE_URL` as the
SQLite default. Then:

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

Check http://localhost:8000/health and http://localhost:8000/docs.

**Frontend** (second terminal):

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:3000, register (any email; it is your local database), create an organization in INR, then
**Business Data Hub → Load ABC Retail demo**. This loads a synthetic company, so every screen has data.

**Tests and checks** (run these before every pull request):

```powershell
cd backend;  .\.venv\Scripts\python.exe -m pytest -q
cd frontend; npm run lint; npm test; npm run typecheck
```

The experiments E7-E10 need the public datasets in `data/`; without them they are skipped. See
[DATASETS.md](DATASETS.md) for how to download and convert them.

## 4. How to make a change

1. Make sure your `main` is current: `git checkout main` then `git pull`.
2. Create a branch named after the task: `git checkout -b c3-reverse-causation-check`.
3. Make the change, with a test that would fail without it.
4. Run the tests and checks above.
5. Commit with a message that says what changed and why, then `git push -u origin <branch>`.
6. Open a pull request on GitHub. CI runs the backend and frontend tests on it. Ask the part owner or Suhas to review.
7. After approval, merge. Merging to `main` redeploys the live site automatically (Render and Vercel), and new
   database migrations run on the API's next start.

Rules:

* **Never push straight to `main`.** It goes live within minutes.
* **Never commit secrets** (`.env`, `.env.local`, passwords, connection strings). They are git-ignored; keep it that way.
* **Database changes need an Alembic migration** in `backend/alembic/versions/`, numbered after the last one. Prefer
  adding nullable columns over renaming or deleting, because live data exists.
* **Keep the honesty rules of the project:** label synthetic and assumed data, never report a result that was not
  measured, and record negative results. Update `docs/PROGRESS.md` with what you changed and how you tested it.
* **Record your work honestly.** Commit from your own GitHub account. Earlier commits carry
  `Co-Authored-By: Claude`, because they were written with an AI assistant; if you use one, say so in the same way.
  Check the college's rules on AI use and tell the guide what was built with it.

## 5. The live site

| | Address |
|---|---|
| Web app | https://nexus-iq-rouge.vercel.app |
| API | https://nexusiq-api-0c7i.onrender.com (`/health`, `/docs`) |

* Register your own account on the live site. The organization owner can then add you to an organization by email
  (**Settings → Members**) with a role (Owner, Admin, Finance Manager, Operations Manager, Analyst).
* The live database holds three real-data organizations (Online Retail II, M5, BPI 2019) and the owner's own
  organization. Test in a new organization of your own, not in those.
* The free API sleeps after about 15 minutes without traffic; the first request then takes up to a minute.
* Reconciliation or planning on the large Online Retail II organization may run out of the free server's 512 MB of
  memory and restart the API.
* Hosting accounts (Neon, Render, Vercel) belong to Suhas. Ask Suhas for logs; credentials are never shared.

## 6. Learning your part for the viva

For your part, you should be able to answer, without notes:

1. What problem does it solve, and why do the simpler baselines (B0-B4 in [EXPERIMENTS.md](EXPERIMENTS.md)) fall
   short?
2. What are its inputs and outputs? Show them on the live site or the local demo.
3. Which algorithm or library does the work, and why that one?
4. Which experiments test it, what did they find, including the negative results, and what are the limitations
   listed in [PROGRESS.md](PROGRESS.md)?
5. What did **you** change or add, and how did you test it?

A good way to learn a part: read the design doc, run its tests, put a breakpoint or `print` in the main service
function, use the matching screen with the demo data, and explain the flow to someone else in the team.

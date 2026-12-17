# C5 — Decision Assurance, Outcomes, Reports and the Guarded Copilot

Milestone 7 turns a C4 plan into a **decision** that people can approve, reject or modify. Each decision has a
tamper-evident record, an execution trail and outcome evaluations. The milestone also adds a Reports Centre and a
read-only copilot that does not use a language model.

Code: `backend/app/services/decisions/`, `backend/app/services/reports/`, `backend/app/services/copilot/`,
`backend/app/api/routes/{decisions,reports,copilot}.py`. Screens: `/app/decisions`, `/app/approvals`,
`/app/outcomes`, `/app/reports`, `/app/copilot`.

## 1. Decision Assurance Record (DAR)

A DAR is composed **once**, when the decision is created, and stored as JSON with schema `nexusiq-dar-1`. It holds:

* **Decision:** the reference (`DAR-0001`, or `DAR-0001 r2` for a revision), title, rationale, requester and
  creation time.
* **Plan:** the chosen C4 alternative, its settings, ordered actions, purchase spend, fill rate and feasibility.
  Modified revisions also hold the diff against the optimiser's orders.
* **Evidence:** the latest C2 evidence-readiness snapshot for each product in the plan, with its gate status and
  reasons.
* **Stress test:** a summary of the cited SimPy scenario run.
* **Data:** the organization's data fingerprint when the plan was made, and whether the data is synthetic.
* **Cited artifacts:** the id and content hash of the plan, each evidence snapshot, any C3 intervention and the
  scenario run.
* **Caveats:** four fixed statements about what the record does and does not claim.

**Labels.** Every number keeps its epistemic label: `OPTIMISED_ON_FORECAST`, `PREDICTIVE` demand basis, `SIMULATED`
stress results, and `SYNTHETIC` data where it applies.

### Hashing

* `record_hash = SHA-256(canonical JSON)`. Canonical JSON uses sorted keys and the separators `(",", ":")`.
* Approvals and execution events form two **hash chains**. Each entry stores
  `entry_hash = SHA-256(canonical {"prev": prev_hash, "content": content})`, where `prev_hash` is the previous
  entry's hash (empty for the first).
* The tables `approvals` and `execution_events` are **append-only**. ORM `before_update` and `before_delete`
  listeners raise `AppendOnlyError`.
* Each decision row **anchors** both chains: `approval_head` / `approval_count` and `execution_head` /
  `execution_count` hold the newest entry's hash and the chain length, updated on every append. Migration
  `0008_c5_chain_anchors` backfilled existing decisions from their trails as they stood (trust on first use).

### Verification

`GET /decisions/{id}/assurance` recomputes and reports four checks:

| Check | What is recomputed |
|---|---|
| `record_hash` | The hash of the stored record |
| `artifacts` | Each cited artifact's hash from the live row: plan `{problem, result}`, evidence snapshot content, other results |
| `approval_chain` | Every approval entry hash, in sequence, and that the chain ends at the decision's anchor |
| `execution_chain` | Every execution event hash, in sequence, and that the chain ends at the decision's anchor |

Any edit to the record, to a cited artifact or to a chain entry, or a deleted chain entry (including the newest),
fails verification. The response also returns the `anchors`, and the exported DAR report prints them. A kept copy of
an export therefore shows a trail that was later cut even if the anchor in the database was moved back as well.
**Data currency** is reported separately. If the organization's data changed after the plan, the record is
*intact but stale*. That is information, not tampering.

## 2. Approval gates

When someone with `decision:approve` opens a pending decision, the gates are evaluated against that person.

**Hard gates** block approval:

| Gate | Blocks when |
|---|---|
| `record_integrity` | Verification fails |
| `plan_feasible` | The chosen alternative is not feasible |
| `data_current` | The data changed since the plan was made: re-plan first |
| `evidence` | A product's evidence is `INSUFFICIENT` |
| `separation_of_duties` | The approver is the requester and another approver exists (four-eyes rule) |

**Warning gates** need an explicit `acknowledge_warnings`:

* evidence `CONDITIONAL` or missing;
* evidence older than the data;
* no stress test, or a stress run that breached the cash reserve;
* orders modified from the optimiser's plan;
* synthetic data;
* self-approval when the requester is the only approver.

Without the acknowledgement the API returns `409 acknowledgement_required`. A hard gate returns
`409 approval_blocked`. The gates evaluated, and their results, are stored in the approval chain entry.

**Modify** creates a new revision with the same number, `revision + 1` and `parent_id`. The independent C4
evaluator re-checks the modified orders for feasibility and cash, and the old decision is marked `superseded`.
Unknown SKUs, arrivals after the horizon and no-op modifications are rejected.

**RBAC.**

| Permission | Roles |
|---|---|
| `decision:read` | All roles |
| `decision:create` | Analyst, Ops Manager, Finance Manager, Owner |
| `decision:approve` | Owner, Finance Manager, Ops Manager |

Admin can read decisions but cannot create or approve them.

## 3. Execution events

An approved decision moves to `executing` when its first event is recorded. The event types are:

* `order_placed`
* `order_received`
* `payment_made`
* `action_skipped`
* `note`

**Validation.** The API rejects:

* an unknown event type or action, or an event that does not match its action;
* a date before the plan start;
* any event after the action was skipped;
* a duplicate event;
* a receipt before the order was placed;
* a non-positive quantity.

**Deviation.** Each event stores its deviation from the plan as `days_late`, `qty_diff` and `amount_diff`.

**Use in replay.** `executed_orders()` turns the events into the orders the simulator replays:

* a late placement shifts the arrival;
* a short receipt becomes a delivered share;
* a skipped action is dropped;
* actions with no events are replayed **as planned**, and the screens say so.

## 4. Outcome evaluations

Outcome evaluations run as background jobs (`c5_outcome`), engine version `c5-outcomes-2`. Each result is hashed.

### SIMULATED

The decision as executed is replayed with common random numbers against the reorder-point baseline. The run count
and seed are user-set and the result is reproducible by seed. Reported:

* realised metrics vs the plan's prediction: contribution, fill rate, lost units, lowest cash and breach days. Both
  sides leave out the cost of purchase orders that were already open before the plan (since `c5-outcomes-2`; version 1
  charged it to the replay only, so a plan with open orders could wrongly read `BELOW_PREDICTION`);
* the paired difference vs the baseline, with a 95 % normal confidence interval.

The verdict is one of `MET_PREDICTION`, `BELOW_PREDICTION` or `CASH_RESERVE_BREACHED`.

### OBSERVED

Uses only sales, cash and stock records for the plan period that were **imported after the plan was made**. This
excludes the plan's own day-0 snapshot. The verdict is one of:

* `NO_OBSERVATIONS`
* `PARTIAL_WINDOW` (with coverage)
* `FULL_WINDOW`

**Waterfall.** The gap between predicted and observed is split by replaying the model in steps:

```
predicted → + execution effect (orders as executed) → + demand effect (observed demand) → + unexplained → observed
```

The parts sum exactly to the observed value. This is done for cash on the last observed cash day, and for units
sold.

**Product coverage.** Only products with imported sales in the window use observed demand. Other products are
replayed on their forecast and marked *not imported*, and unit totals cover observed products only. Otherwise a
product that simply was not uploaded would look like zero demand.

**Matched baseline.** The reorder-point policy is replayed on the same observed demand. It is labelled
`SIMULATED_COUNTERFACTUAL`.

**Caveats** are shown with every result:

* sales understate demand during stockouts;
* days after the last observation are replayed on the forecast;
* the decomposition is model-based attribution, not a causal effect of the decision alone.

**Label.** `OBSERVED` comes from the observation rows' own `is_synthetic` flags, not from the plan's.

**Outcome hashes.** An outcome's `content_hash` covers its result without the runtime in seconds. Before M8 it
included the runtime, so two identical evaluations never matched.

## 5. Reports Centre

`GET /reports` lists the catalogue with an `allowed` flag per report.
`GET /reports/{key}?format=…&decision_id=…` returns the file with a `Content-Disposition` header.

| Report | Formats | Extra permission |
|---|---|---|
| Executive summary | HTML, JSON | — |
| Decision Assurance Record (per decision) | HTML, JSON | — |
| Decision register | CSV, JSON | — |
| Decision actions and execution (per decision) | CSV, JSON | — |
| Inventory position | CSV, JSON | — |
| Reconciliation exceptions | CSV, JSON | `finance:read` |
| Trial balance | CSV, JSON | `finance:read` |
| Audit trail (latest 1,000) | CSV, JSON | `audit:read` |

**Report content.** Every report carries:

* the organization;
* the generation time;
* the current data fingerprint;
* the data label;
* the statement "no language model involved".

The Decision Assurance Record report also re-runs verification at export time.

**Export safety.**

* CSV cells that start with `= + - @`, a tab or a carriage return are prefixed with an apostrophe, to stop formula
  injection. Plain numbers such as `-12.5` are left as numbers.
* HTML output is escaped.
* Every export is audited as `report.exported`.

## 6. Guarded copilot

The copilot does **not** use a language model. A question passes through guards, then keyword-scored rules route
it to one fixed, read-only tool. The answer text is filled from that tool's result and cites the records used.

**Guards**, applied in order:

| Guard | Refuses |
|---|---|
| `empty`, `too_long` | Blank questions, or questions over 500 characters |
| `prompt_injection` | "ignore previous instructions", "system prompt", role-play and similar |
| `sql` | SQL statements |
| `write_request` | Questions that start with approve, reject, order, pay, delete, change and similar |
| `out_of_scope` | Questions no tool matches |
| `permission` | Questions whose tool needs a permission the user lacks (financial tools need `finance:read`) |

**Tools:**

* cash position (cites the cash balance row);
* KPIs;
* stock of a product;
* reconciliation exceptions;
* latest plan;
* stress test;
* pending decisions;
* one decision (shows the latest outcome of each kind);
* evidence for a product;
* outcomes;
* help.

**Read-only enforcement.** After a tool runs, the copilot raises an error if the database session has pending
writes. Each question is audited as `copilot.asked`, and the response says `llm_used: false`.

## 7. Verification results

These are the results of the tests and the browser check. Counts are in [PROGRESS.md](PROGRESS.md).

| Area | Result |
|---|---|
| Tamper detection | Editing the record, a cited plan or a snapshot fails verification. Deleting any trail entry, including the newest, fails verification. |
| Gates | Stale data blocks approval. Four-eyes is enforced when a second approver exists. Warnings need acknowledgement. |
| Simulated outcome | Reproducible by seed |
| Observed outcome | Waterfall parts sum to the observed value. Products not imported are excluded from unit totals. |
| Reports | Role-gated reports refuse roles without the permission. CSV formula cells are neutralised. |
| Copilot | Write, injection, SQL and out-of-scope questions are refused. Answers cite their source records. |

## 8. Limitations

* **Model-based attribution.** The observed attribution comes from replaying the model. The "unexplained" remainder
  absorbs model error, and the decomposition is not a causal estimate.
* **Manual execution events.** Events are entered by hand and are not matched automatically to imported purchase
  orders, receipts or payments.
* **Sole approver.** Self-approval is allowed only when the requester is the organization's only approver, and it
  raises a warning.
* **No language model.** The copilot does no language-model phrasing. Questions outside the keyword rules are
  refused, not interpreted.
* **Anchor inside the database.** M8 experiment E6 first found that deleting the *newest* approval or execution
  event went undetected (0 of 20), because the chains had no anchored head. The anchor on the decision row closes
  that: tail deletions are now detected 20 of 20. An attacker who can also rewrite the decision row and move the
  anchor back is still not caught inside the database (0 of 10 in E6). Only an anchor copy held elsewhere, such as an
  exported DAR, shows it. Nothing anchors the heads automatically outside the database (no external timestamping).
* **Runtime in hashes.** Since M8, outcome hashes cover the deterministic result only, so an identical replay
  request gives an identical hash. Plan, stress-run and C3 hashes still include the runtime in seconds. Changing
  them would invalidate records that are already stored, so the content is reproducible but the hash of a re-run
  is not.
* **Stale data.** A decision created on data that later changes must be re-planned before approval. There is no
  partial "re-baseline".

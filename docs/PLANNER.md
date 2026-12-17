# C4 — Liquidity-constrained, execution-robust planner

NexusIQ turns the reconciled state into an **ordered replenishment plan** that keeps the minimum cash reserve and
respects supplier lead times, capacity and payment terms. It then **stress-tests** the plan with a SimPy
discrete-event simulation of late or short deliveries, rejected orders, late customer payments and demand shifts,
and **replans** from the realised state when a disruption makes the rest of the plan break a constraint.

Engine `c4-planner-2`. Code: `backend/app/services/planner/` (`problem.py`, `cpsat.py`, `evaluate.py`,
`simulate.py`, `engine.py`). Screen: **Planner & Scenarios** (`/app/planner`).

## Inputs (from committed data, with provenance)

The problem is built from the C2 evidence context of each product, so each input says where it came from.

| Input | Source |
|---|---|
| Demand per day | Mean daily sales units over the last 8 weeks (a **predictive** forecast), times an optional uplift; optionally plus C3 promotion effects |
| Stock on hand, open POs | Latest inventory snapshot rolled forward; open purchase-order quantities |
| Supplier, purchase cost | Supplier and unit cost of the latest PO for the product |
| Lead time, payment terms | Supplier master if declared, else the median observed (PO date to first receipt; invoice to due date) |
| Weekly capacity | Supplier master; a supplier without one is treated as unconstrained (warning shown) |
| Cash, minimum cash | Latest cash balance and its declared reserve (the reserve can be overridden per plan) |
| Open payables and receivables | Unpaid invoices by due date |
| Collection lag | Median days from customer invoice to payment |

A product without sales history, supplier or lead time is excluded with the reason. With no snapshot, no cash
balance or no minimum cash, the request fails with a clear error code.

**C3 link.** A plan can include a C3 promotion analysis: for the analysis's promotion days the promoted product's
price is discounted and each product's demand changes by its estimated effect per day. The plan inherits the
estimate's label (causal or predictive).

## Model (OR-Tools CP-SAT)

Daily buckets over a 14–56-day horizon (default 42, long enough for 30–45-day supplier terms to fall inside it).

* **Decisions:** integer order quantity per product and day, and a binary order indicator. An order can only be
  placed on a day whose delivery lands inside the horizon.
* **Stock balance:** closing stock = previous + arrivals − sales, ≥ 0; sales ≤ demand. Unmet demand is lost.
* **Cash:** cash at the end of every day ≥ reserve. Customer receipts arrive `collect_lag` days after each sale.
  Supplier payments fall on arrival + terms. Known open invoices are paid or collected on their due dates.
* **Liquidity at the horizon end:** cash + receivables still to come − payables still to pay ≥ reserve. Payments
  that fall after the horizon cannot be ignored.
* **Supplier capacity** per week of order placement; optional **purchase budget**.
* **Service level** per product: units sold ≥ target × (demand − shortfall that no order can prevent before the
  earliest possible delivery).
* **Objective (maximised):** revenue − purchases + closing stock at cost − holding (24 %/year) − ordering cost
  (₹1,000 per order line) − goodwill penalty on lost units (20 % of price) − a soft penalty for ending below 7 days
  of cover.

Money is scaled by 10,000 to keep the model integral. The solver uses one worker, a fixed seed and a
*deterministic* work budget, so the same inputs give the same plan. It stops within 0.05 % of the proven bound, and
the gap is reported.

**Independent check.** Every plan, including the baseline and replanned ones, is replayed by `evaluate.py`, which
does not use the solver and checks every constraint. It sells stock while it lasts, which is never worse for cash
than the model's own sales schedule. Its verdict is the one shown, and its objective matches the solver's to within
₹1 on the demo.

## Alternatives, recommendation and fallback

| Alternative | Settings |
|---|---|
| Balanced | The requested service level and reserve |
| Cash-conservative | 20 % extra reserve; service level 10 points lower |
| Service-first | At least 99 % service; three times the shortage penalty |
| Reorder-point rule (baseline) | Classic (s, S) policy: order up to lead time + 21 days of demand when stock + on order falls to lead time + 7 days. Ignores cash and capacity; not optimised |

* **Recommended:** Balanced if it is feasible, else the feasible optimised alternative with the best objective.
* **Fallback:** the most conservative other feasible plan (highest lowest cash).
* **Infeasible:** when an alternative has no feasible plan, the same model is solved with slack variables in three
  steps: least cash shortfall, then least service shortfall, then best objective. The non-zero slacks are the
  explanation. A cash shortfall is classed as **inherent** when the no-order cash path breaks the reserve on the
  same days. The explanation lists the largest payables due and suggests options, such as later due dates,
  collecting receivables, or a lower reserve with the level it would need.

The output for each alternative is:

* an **action sequence**: purchase orders by date, with arrival and payment dates and a rationale; the supplier
  payments they create; and products with accepted shortfall or no order;
* a **constraint report**;
* daily cash and stock paths.

## Stress test (SimPy) and replanning

Each run replays the horizon as a discrete-event simulation. Deliveries are SimPy processes that wait for their
possibly delayed arrival, add the delivered share to stock and book the supplier payment. Each day, the plan's
orders are placed and realised demand is served from stock. Realised demand is Poisson around the forecast, shifted
by the scenario. Sales are booked for collection, delayed if the scenario says so, and the day's cash moves.

| Scenario | Disruption |
|---|---|
| base | Demand noise only |
| supplier_delay | Every delivery 7 days late |
| partial_delivery | 60 % of each order delivered |
| order_rejected | The supplier rejects the plan's first order |
| late_collection | Every receivable collected 14 days late |
| demand_surge / demand_drop | Demand ±30 % |
| combined | Deliveries +7 days, receivables +14 days, demand +15 % |
| random_mix | Per order and day: 30 % chance of a 3–10-day delay, 20 % chance of a 50–90 % delivery; 30 % of receivables 7–21 days late; demand ±15 % per run |

Each run is played twice on the same random draws (common random numbers): **as planned**, and **with replanning**.

**Replanning trigger.** A deviation is detected when any of these happen:

* a delivery is late or short;
* an order is rejected;
* a receivable is late;
* realised demand is more than 25 % off forecast after a week.

The rest of the plan is then projected from the realised state. CP-SAT re-solves the remaining horizon, using the
least-violation model, only if the projection breaks one of these:

* cash, liquidity, capacity or budget;
* the service target, by more than 5 points.

Smaller misses are demand noise and would make the plan churn. At most 3 replans per run. The replanner is assumed
to be told the new date of a late delivery or receivable. It assumes later orders from a late supplier will slip by
the lateness seen so far. It rescales the demand forecast by realised ÷ forecast once a week has been observed.

**Reported per scenario and arm:**

* contribution: mean, 5th percentile and worst. It is counted as in the plan: purchase orders already open before the
  plan are committed, so their cost is paid in cash but is not charged against the plan (since `c4-planner-2`);
* fill rate: mean and worst;
* share of runs that went below the reserve during the horizon, or at its end;
* lowest cash;
* lost units;
* replans per run, and replanning success (share of replanned runs with no reserve breach after the first replan);
* cash paths: median and 5th percentile;
* an example replan log.

Results are labelled **SIMULATED**.

## Persistence and API

* **`plans`:** parameters, stored problem, result, outcome, recommended and fallback, data fingerprint, a SHA-256
  content hash over problem and result, and the C3 link.
* **`plan_alternatives`:** with the constraint report.
* **`plan_actions`:** the ordered actions.
* **`scenario_runs`:** each stress test, with its own content hash.
* **`model_runs`:** engine and software versions and timings.
* Audit actions: `plan.optimized`, `plan.simulated`.
* A plan is marked **stale** when the organization's data has changed since it was made. A stress test always
  replays the stored problem, never re-read data.

| Method | Route | Permission |
|---|---|---|
| GET | `/api/v1/plans/options` | `decision:read` |
| GET | `/api/v1/plans/inputs?horizon_days=&demand_uplift=&min_cash=` (not saved) | `decision:read` |
| POST | `/api/v1/plans/optimize` → 202 job | `decision:create` |
| POST | `/api/v1/plans/{id}/simulate` → 202 job | `decision:create` |
| GET | `/api/v1/plans`, `/api/v1/plans/{id}` | `decision:read` |

## Results on the synthetic ABC Retail demo (2026-12-04, local run)

The inputs:

* 8 products, 3 suppliers, 42-day horizon from 2026-11-30;
* demand +100 % (to make the plan order), 95 % service;
* cash ₹15,67,701 against a ₹5,00,000 reserve;
* customers pay after a median of 21 days; SUP-03's lead time (15 days) and terms (30 days) are observed, not
  declared.

**Plan.** All three optimised alternatives are feasible and recommend the same 8 order lines:

* purchases ₹4,31,295, fill rate 100 %, contribution ₹6,95,570 (Balanced);
* CP-SAT optimal within 0.001 %, 0.66 s; the whole plan with three alternatives took 1.6 s.

The reorder-point baseline places 16 order lines (₹6,17,960) for a lower contribution of ₹6,86,738. The reserve
does not bind here: payments fall 37–55 days out and collections start after 21 days.

**Stress test** (Balanced plan, 5 runs per scenario; as planned / with replanning; no scenario went below the
reserve):

| Scenario | Contribution (mean) | Fill rate | Replans per run |
|---|---|---|---|
| base | ₹6,94,714 / ₹6,94,714 | 98.1 % / 98.1 % | 0 |
| supplier_delay | ₹6,60,447 / ₹6,58,284 | 85.6 % / 86.9 % | 2.2 |
| partial_delivery | ₹6,78,507 / ₹6,87,275 | 95.5 % / 98.3 % | 2.4 |
| late_collection | ₹6,93,669 / ₹6,94,554 | 98.6 % / 99.1 % | 2.2 |
| demand_surge | ₹7,25,060 / ₹7,57,826 | 84.3 % / 98.5 % | 1.8 |
| combined | ₹6,68,660 / ₹6,80,238 | 76.5 % / 83.8 % | 3.0 |

Under late collection, the lowest cash fell to ₹14,87,954. Under supplier delay, replanning recovered 1.3 points of
fill but cost ₹2,163 of contribution: the replacement orders are late too.

**Infeasible case.** With a ₹16,00,000 reserve, every alternative is infeasible. The explanation says that even
with no new orders, cash falls below the reserve on 5 days from 2026-12-02 (shortfall up to ₹30,143). It names the
largest payable (₹71,797 due 2026-12-02) and the highest reserve that could hold (₹15,69,857).

## Limitations

* **The deterministic plan is just in time.** Orders arrive with 0–7 units left, so a 7-day supplier delay drops
  fill to about 86 %. There is no safety-stock or scenario-robust variant yet: robustness is measured by the stress
  test, not built into the plan. A robust alternative, for example planning against inflated lead times or demand,
  is a candidate for M8.
* Demand is a flat moving average: no weekday or trend pattern, and no forecast uncertainty inside the optimiser.
* One supplier per product (the latest PO's). Supplier substitution and payment-term negotiation are not decision
  variables yet; they appear only as suggestions.
* Capacity is per week of order placement; a supplier without declared capacity is unconstrained.
* Ordering cost is not a cash flow; holding and goodwill penalties are fixed parameters.
* The replanner knows the new date of a late delivery or receivable once the delay is detected; it does not
  anticipate disruptions.
* On the demo the reserve does not bind at normal demand; the binding and infeasible cases are exercised in tests
  and by overriding the reserve.

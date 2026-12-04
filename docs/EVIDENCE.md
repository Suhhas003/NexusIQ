# C2 — Decision-Specific Evidence Readiness and Value of Information

Contribution 2 answers one question before any plan is built: **is the evidence good enough to make this decision now,
and if not, which missing information is worth getting?** It never decides for the user and never changes source data.

Code: `backend/app/services/c2/` (`context.py`, `requirements.py`, `gates.py`, `voi.py`, `engine.py`),
routes in `backend/app/api/routes/evidence.py`, screen at `/app/evidence`.

## Pipeline

1. **Context** (`context.py`). Assembles every input the decision needs from committed records and the latest
   reconciliation run, each with provenance:
   - `declared`: a value present in master data (for example a supplier's lead time);
   - `derived`: computed from records (for example observed lead time from PO→GRN dates);
   - `submitted`: supplied by a user for this request only;
   - `computed`: produced by the C1 reconciliation (for example a stock roll-forward).

   Every source carries the dataset version and row numbers it came from.
2. **Gates** (`gates.py`). Each requirement becomes a checklist item with status PASS, WARN or FAIL, a message, the value,
   its age, its basis and its sources.
3. **Readiness.**
   - Any hard FAIL → `INSUFFICIENT`.
   - Otherwise any WARN → `CONDITIONAL`.
   - Otherwise → `READY`.
4. **Value of information** (`voi.py`). Runs only for decision types with a model (inventory replenishment today).
5. **Recommended action** (`engine.py`):

   | Readiness | Condition | Action |
   |---|---|---|
   | READY | — | `PROCEED` |
   | INSUFFICIENT | a failed item cannot be acquired (e.g. no demand history) | `ABSTAIN` |
   | INSUFFICIENT | acquiring the missing items takes longer than the deadline (default 7 days) | `ABSTAIN` |
   | INSUFFICIENT | otherwise | `REQUEST_INFORMATION` |
   | CONDITIONAL | best net VOI > threshold (default ₹500) | `REQUEST_INFORMATION` |
   | CONDITIONAL | otherwise | `CONSERVATIVE_ALTERNATIVES` |

6. **Snapshot.** Each evaluation of a saved request is stored as an immutable `evidence_snapshots` row with a sequence
   number, the data fingerprint, the reconciliation run id, the engine version and a SHA-256 `content_hash` of the full
   result. Re-evaluation adds a new snapshot; earlier ones are never changed.

## Decision types and requirements

**Inventory replenishment** (one SKU, VOI model on):

| Item | Hard | Acquirable | Assumed cost / days |
|---|---|---|---|
| Current reconciliation run | yes | re-run C1 | — |
| Product cost and price | yes | no | — |
| Demand history (≥ 4 weeks, 8 recommended) | yes | **no** | — |
| Current on-hand stock (fresh ≤ 7 days, stale limit 30) | yes | count stock | ₹500 / 1 day |
| Supplier | yes | no | — |
| Supplier lead time | yes | ask supplier | ₹200 / 2 days |
| Supplier payment terms | yes | ask supplier | ₹200 / 2 days |
| Cash balance and minimum reserve | yes | submit | — |
| Supplier capacity | soft | ask supplier | — |
| Open payables and receivables | soft | — | — |

A value observed from at least 3 records but not declared is a WARN, not a PASS: it is evidence, but weaker than a
stated term. A stock count whose snapshot disagrees with the C1 roll-forward is **disputed** (WARN).

**Promotion evaluation** (no VOI model yet): reconciliation, product master, demand history, price variation, related
products (soft). Its causal estimate arrives with C3 in M5.

Users can submit `lead_time_days`, `payment_terms_days`, `on_hand_qty`, `cash_balance`, `min_cash_reserve` and
`supplier_capacity_per_week`, each range-checked. A submission applies to that request only, is labelled `submitted`,
and never overwrites the source data.

## VOI model (`c2-replenishment-mc-1`)

A Monte Carlo replenishment model, labelled **PREDICTIVE_SIMULATION** in every result.

- **Horizon and sampling.** 42 days, 2,000 samples, seed 2026. Order quantities are a 25-point grid.
- **Utility per sample:**
  - margin × units sold;
  - minus holding cost (24 % a year of purchase cost);
  - minus goodwill (20 % of price per unit short);
  - minus 5 × the lowest cash shortfall below the minimum reserve.
- **Cash path.** Balance + open receivables − open payables on their due dates − this order paid at lead time +
  payment terms.
- **Priors for unknown inputs.** Lead time uniform 3–30 days. Payment terms one of 0, 15, 30, 45 or 60 days.
- **Stale stock.** The count minus resampled demand over the unrecorded days, plus noise (sd 25 % of expected demand).
- **Disputed stock.** The snapshot or the roll-forward, with equal probability.
- **VOI of an input.** The expected-utility gain from choosing the order after learning that input instead of before.
  It is computed by **cross-fitting** over two halves of the samples, so the same draws do not both choose and score the
  order (no optimistic bias). Inputs with no spread (declared, submitted or constant) get no VOI row.
- **Net VOI** = VOI − the assumed acquisition cost.
- **Alternatives shown:**
  - the expected-best order;
  - the robust order (best worst-decile utility);
  - "do not order now" when neither of the others is zero.

  Identical alternatives are merged.

All assumptions are returned with each result and shown in the UI. Acquisition costs and days are planning assumptions
of the prototype, not measured values.

## API

| Method | Route | Permission | Saves |
|---|---|---|---|
| GET | `/api/v1/decision-readiness/types` | `decision:read` | no |
| GET | `/api/v1/decision-readiness/{type}?sku=&as_of=` | `decision:read` | no |
| POST | `/api/v1/information/voi` | `decision:read` | no |
| POST | `/api/v1/decision-requests` | `decision:create` | request + snapshot 1 |
| GET | `/api/v1/decision-requests`, `/api/v1/decision-requests/{id}` | `decision:read` | — |
| POST | `/api/v1/decision-requests/{id}/evaluate` | `decision:create` | new snapshot |
| POST | `/api/v1/decision-requests/{id}/submissions` | `decision:create` | submission + new snapshot |

Audit actions: `decision_request.created`, `evidence.evaluated`, `evidence.submitted`.

`as_of` defaults to the latest stock-snapshot date in the data. A request is flagged **stale** when the committed data
fingerprint has changed since its last snapshot.

## Results on the synthetic demo (dev database, 2026-12-04)

- SKU-A, SKU-B, SKU-E, SKU-F and SKU-H: READY → PROCEED.
- SKU-C and SKU-G (supplier SUP-03, lead time and terms only observed): CONDITIONAL → CONSERVATIVE_ALTERNATIVES.
  The lead-time VOI is ₹0, because the observed lead time is tight (13–16 days) and does not change the best order.
- SKU-D (stock disputed: snapshot 445 vs roll-forward 405): CONDITIONAL → CONSERVATIVE_ALTERNATIVES, VOI ₹0.

The demo company holds ample stock, so most SKUs proceed. Tests construct the INSUFFICIENT, REQUEST_INFORMATION and
ABSTAIN paths explicitly (`tests/test_c2_evidence.py`, `tests/test_c2_api.py`).

## Limitations

- One VOI model (single-SKU replenishment). Promotion evaluation has gates only.
- Demand is resampled from recent history with no trend, seasonality or promotion adjustment.
- Priors for unknown lead time and terms are broad and fixed, not learned from other suppliers.
- Acquisition costs and days are fixed planning assumptions.

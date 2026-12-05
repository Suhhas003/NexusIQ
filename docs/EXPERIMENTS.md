# NexusIQ — Research evaluation

The evaluation has two parts, and every experiment states its data label.

* **Part A (E1–E6): SIMULATED on SYNTHETIC data.** Seeded simulations of synthetic worlds with known ground truth, so accuracy can be measured. None of it is a measured business result.
* **Part B (E7–E10): REAL public data** (Online Retail II, M5, BPI Challenge 2019, Olist; see [DATASETS.md](DATASETS.md)). Demand, prices, orders and events are real; where a dataset lacks costs, suppliers, stock or cash, those are reconstructed under stated assumptions and say so. Real data has no answer key for most questions, so Part B tests behaviour on real patterns, and accuracy only where the data itself provides a reference (E8, E10).

Generated 2026-12-04T11:24:29+00:00 at scale `full` by `python -m research.run_all`. Raw results (every case) are in [`docs/results/`](results/). Part A reproduces exactly on the same software versions; Part B needs the downloaded datasets.

## Baselines

| Key | Baseline | Information it uses |
|---|---|---|
| B0 | Traditional BI | KPIs and reports only; it makes no recommendation, so its outcome is the status quo |
| B1 | Predictive analytics | Demand forecast → order-up-to quantity; no optimiser, no cash view (E4); naive correlational effects (E3) |
| B2 | Rule-based | Reorder point (s, S) with fixed thresholds; ignores cash and capacity |
| B3 | Predict-then-optimise | CP-SAT on the forecast with stock, supplier and cash-balance constraints, but not the ledger's scheduled payables and receivables |
| B4 | Process-only policy | The same optimiser on process data with no financial constraints |
| — | NexusIQ full | NexusIQ full (reconciled cash state), plus C2 evidence, C3 spillovers, replanning and C5 verification where the experiment exercises them |

## Ablations

| Module removed | Experiment | How it is removed |
|---|---|---|
| No financial reconciliation graph (C1) | E2, E4 | E2: no validator, so injected defects go undetected and the altered stock count is used as true. E4: B3, the optimiser without the ledger's payables and receivables. |
| No decision-specific evidence acquisition (C2) | E1 | Missing values filled with fixed defaults; no requests, no VOI, no abstention. |
| No causal spillover estimation (C3) | E3 | Single-item double ML: the target's effect only. |
| No execution-noise modelling / replanning (C4) | E5 | The same plan played as planned on the same draws. |
| No decision provenance and outcome evaluation (C5) | E6 | No hashes or trails: tampering cannot be detected; no matched-baseline evaluation. |

## Summary of findings

### Part A — synthetic, known ground truth

**E1 Data-missingness stress.** Poor decisions over all cases: 81/300 without the evidence engine vs 22/300 with C2. C2 spent 245 on information per decision on average, against 900 for confirming every uncertain item. C2 abstained in 0 case(s): with acquirable items and a 7-day deadline, missing evidence leads to requests rather than abstention.

**E2 Process-finance reconciliation.** C1 detected 30/30 injected defects above tolerance with the exact code and object; the 0.3 % invoice variance was detected in 0/3 companies (it is inside the 0.5 % matching tolerance by design). The altered stock count was flagged as disputed by C2 in 3/3 companies. Committing data after reconciliation made the evidence INSUFFICIENT in 3/3 companies (the reconciliation gate fails until reconciliation is re-run). Without C1 (ablation) none of these checks exist: detection is zero by construction and the planner reads the altered count as true.

**E3 Cross-product intervention (spillovers).** Correct promotion decisions: Single-item, naive 9/36; Single-item, double ML (no spillovers) 27/36; Portfolio, naive 9/36; NexusIQ portfolio (double ML, C3) 35/36. Ablation 'no causal spillover estimation' is the single-item double-ML policy: it ignores the substitute's lost margin and the complement's gain.

**E4 Cash-constrained replenishment.** NexusIQ breached the reserve in 16/36 worlds; B3 (optimiser without ledger payables and receivables) in 13/36. NexusIQ declared 8 world(s) infeasible; in 6 of them every policy, including placing no orders, breached the reserve, so the infeasibility was inherent. Breach severity: mean largest shortfall 4,334 for NexusIQ vs 22,018 for B3 and 52,511 for B2. In worlds NexusIQ found feasible it still breached in 8/28: the plan is optimised on the forecast and runs cash close to the reserve, so demand noise can push it below. This is a negative result for the deterministic plan; the cash-conservative alternative or a buffer trades margin for safety. Ablation 'no financial reconciliation graph' is B3: same optimiser, without the ledger's scheduled cash flows.

**E5 Execution disruption and replanning.** Across all 48 world-scenario cells, replanning changed utility by 19,043 [976, 37,110] (wins/losses/ties 30/12/6). Cells with no reserve breach in any run: 27/48 as planned, 26/48 with replanning. Replanning lowered utility in 12 cell(s): combined, demand_surge, late_collection, random_mix, supplier_delay.

**E6 Outcome verification.** The C5 20-run interval covered the 400-run difference in 139/150 estimates. Tampering detected in 100/100 edits of the record, cited artifacts or trail entries. Deleting the newest trail entry was detected in 20/20 trials, through the chain anchor (head hash and length) kept on the decision row. Before the anchor was added (first M8 run) this was 0/20. Deleting the newest entry and also moving the anchor back to match was detected in 0/10 trials: an attacker who can rewrite both tables consistently is not caught inside the database. Only a copy of the anchor held outside it (for example an exported DAR) would show it.

### Part B — real public data

**E7 Replenishment backtest on real demand.** Online Retail II (UK wholesaler, GBP): NexusIQ utility minus the reorder-point rule (B2) averaged -265 [-381, -150] per cell (9 wins, 26 losses). NexusIQ breached the reserve in 0/35 cells. The 8-week mean forecast had a weighted absolute error of 41% over 28 days. M5 Walmart store CA_1, FOODS_3 (USD): NexusIQ utility minus the reorder-point rule (B2) averaged 8 [-17, 33] per cell (26 wins, 9 losses). NexusIQ breached the reserve in 0/35 cells. The 8-week mean forecast had a weighted absolute error of 23% over 28 days. No policy breached the cash reserve in any cell, including B4, which ignores cash: with the assumed 30-60 day supplier terms almost no purchase is paid inside the 28-day horizon, so the cash constraint did not bind and E7 says nothing about liquidity (E4 does).

**E8 Purchase-to-pay conformance on a real ERP log (BPI Challenge 2019).** NexusIQ reconstructed 5,035 real purchase-order items into 660 variants, recognising the SAP activity names through aliases. Checked against each item's own matching policy, C1 flagged 11/11 real violations (recall 100 %) and 91.7 % of its 12 flagged items are real violations, against 3.1 % of 354 with the single reference process. The flags that were wrong only because the company allows the invoice before the goods receipt are gone. This gain is largely by construction: C1's policy rules and the reference above encode the same reading of the item categories, so the experiment shows that C1 applies a stated policy correctly on a real log, not that the reading is the right one. Counting only the two rules the policies define (invoice before GR, payment before GR), recall is 11/11 and precision 100.0 %; the remaining policy-aware flags are other order departures (listed above), which are anomalies worth review but not the violations this reference counts.

**E9 Price-cut effects on real sales.** M5 Walmart CA_1 FOODS_3 (weekly shelf prices): a price cut raised own sales in 1/1 products; 0/1 passed every automatic check (placebo, overlap, group sizes) and would carry the CAUSAL label once an analyst confirms the adjustment set. Online Retail II (per-order wholesale prices): a price cut raised own sales in 10/10 products; 10/10 passed every automatic check (placebo, overlap, group sizes) and would carry the CAUSAL label once an analyst confirms the adjustment set. 10 estimates are more than double the product's normal daily sales. On Online Retail II this is what wholesale price tiers produce (large orders get lower prices), not a promotion effect: the automatic checks pass, yet the estimates are almost certainly biased. Check-based labelling cannot detect this kind of reverse causation; only the analyst's confirmation step can. Without ground truth these results show whether the estimates are plausible and stable, not whether they are right; E3 measures accuracy on synthetic data with known effects.

**E10 Real data at size: Olist order-to-cash, three months.** Three months of Olist (241,053 rows) loaded with 0 rejected rows in 1.4 min, and reconciliation with process mining took 1.5 min on a temporary SQLite database; peak process memory was 2,617 MB. C1 reported 88 orders as billed but not shipped; 88 of the 88 known cases were found, 0 missed and 0 reported without being expected. Peak memory (2,617 MB) is above the 512 MB of Render's free instance: a dataset of this size needs a larger instance or a smaller upload window.


## E1 — Data-missingness stress

*Question:* Does evidence readiness with value of information reduce poor decisions, and when does it abstain?

*Data label:* `SIMULATED_ON_SYNTHETIC_DATA`

*Runtime:* 53.7 s. *Parameters:* `{"missingness_levels": [0.0, 0.25, 0.5, 0.75, 1.0], "cases_per_level": 60, "horizon_days": 42, "voi_threshold": 500.0, "deadline_days": 7, "ablation_defaults": {"lead_time": 7, "payment_terms": 30, "stock": 0}, "poor_decision": "regret above 10% of the best utility, or a reserve breach", "acquire_all_cost": 900}`

**Poor decisions and regret by missingness level**

| Missing share | Cases | Poor: no evidence engine | Poor: NexusIQ C2 | Regret: no evidence engine | Regret + info cost: NexusIQ C2 | Info cost: NexusIQ C2 | Abstained |
|---|---|---|---|---|---|---|---|
| 0% | 60 | 2 % [0 %, 9 %] | 2 % [0 %, 9 %] | 39 [10, 67] | 33 [7, 59] | 0 [0, 0] | 0 |
| 25% | 60 | 17 % [9 %, 28 %] | 13 % [7 %, 24 %] | 1,686 [190, 3,182] | 1,475 [289, 2,661] | 138 [81, 196] | 0 |
| 50% | 60 | 25 % [16 %, 37 %] | 7 % [3 %, 16 %] | 5,001 [2,545, 7,456] | 472 [258, 686] | 183 [124, 243] | 0 |
| 75% | 60 | 48 % [36 %, 61 %] | 3 % [1 %, 11 %] | 13,655 [8,026, 19,283] | 956 [298, 1,615] | 403 [327, 480] | 0 |
| 100% | 60 | 43 % [32 %, 56 %] | 12 % [6 %, 22 %] | 10,680 [6,830, 14,531] | 1,863 [674, 3,053] | 500 [427, 573] | 0 |

*Acquiring every uncertain item regardless of value costs 900 per decision and reaches zero regret by construction (the truth is revealed).*

**NexusIQ C2 actions over all cases**

| Action (without asking) | Cases |
|---|---|
| PROCEED | 93 |
| CONSERVATIVE_ALTERNATIVES | 49 |
| REQUEST_INFORMATION | 0 |
| ABSTAIN | 0 |
| requested information first, then decided | 158 |

**When does C2 ask? Share of cases where each item was requested, by its evidence state**

| Item state | Cases | Requested |
|---|---|---|
| lead: declared | 150 | 0 % [0 %, 2 %] |
| lead: observed | 71 | 4 % [1 %, 12 %] |
| lead: missing | 79 | 100 % [95 %, 100 %] |
| terms: declared | 139 | 0 % [0 %, 3 %] |
| terms: observed | 75 | 9 % [5 %, 18 %] |
| terms: missing | 86 | 100 % [96 %, 100 %] |
| stock: fresh | 151 | 0 % [0 %, 2 %] |
| stock: stale | 72 | 0 % [0 %, 5 %] |
| stock: missing | 77 | 100 % [95 %, 100 %] |

*Findings:*

* Poor decisions over all cases: 81/300 without the evidence engine vs 22/300 with C2.
* C2 spent 245 on information per decision on average, against 900 for confirming every uncertain item.
* C2 abstained in 0 case(s): with acquirable items and a 7-day deadline, missing evidence leads to requests rather than abstention.

*Limitations:*

* Supplier answers and stock counts return the exact truth when requested; real confirmations can be wrong.
* The truth scorer uses the same utility definition as the C2 model, so the comparison measures information handling, not model misspecification (demand is Poisson at a fixed rate in truth, bootstrapped in the model).
* Ablation defaults (7-day lead time, 30-day terms, zero stock when unknown) are one plausible choice; other defaults would give different ablation numbers.

## E2 — Process-finance reconciliation

*Question:* Do the ledger and graph validators detect inconsistent P2P/O2C/ledger values and stop invalid recommendations?

*Data label:* `SIMULATED_ON_SYNTHETIC_DATA`

*Runtime:* 56.5 s. *Parameters:* `{"generator_seeds": [42, 43, 44], "database": "temporary SQLite, real ingestion + reconciliation pipeline"}`

**Detection of injected defects (3 generated companies, one of each defect per company)**

| Defect | Injected inconsistency | Detected (exact code and object) |
|---|---|---|
| price_variance | Supplier invoice billed 8 % above the received value | 100 % [44 %, 100 %] |
| price_variance_small | Supplier invoice billed 0.3 % above (below the 0.5 % tolerance: a miss is expected) | 0 % [0 %, 56 %] |
| invoice_without_po | Supplier invoice references a purchase order that does not exist | 100 % [44 %, 100 %] |
| over_receipt | Goods receipt quantity above the quantity ordered | 100 % [44 %, 100 %] |
| receipt_without_po | Goods receipt references a purchase order that does not exist | 100 % [44 %, 100 %] |
| over_shipment | Shipment quantity above the quantity ordered | 100 % [44 %, 100 %] |
| billing_variance | Customer invoice billed 10 % above the shipped value | 100 % [44 %, 100 %] |
| overpayment | Customer payment 50 % above the invoice amount | 100 % [44 %, 100 %] |
| unapplied_payment | Payment references an invoice that does not exist | 100 % [44 %, 100 %] |
| inventory_mismatch | Closing stock count 25 units above the roll-forward | 100 % [44 %, 100 %] |
| cash_mismatch | Closing cash balance 75,000 above the roll-forward | 100 % [44 %, 100 %] |
| all above tolerance | All injected defects except the below-tolerance variance | 100 % [89 %, 100 %] |

**Error-level findings on clean data and secondary findings after injection**

| Seed | Errors on clean data | Which (the generator plants some by design) | Extra errors after injection (not one of the injected keys) |
|---|---|---|---|
| 42 | 3 | inventory_mismatch SKU-D@MAIN, price_variance PO-00015, receipt_without_po GRN-99999/SKU-D | 3 |
| 43 | 3 | inventory_mismatch SKU-D@MAIN, price_variance PO-00010, receipt_without_po GRN-99999/SKU-D | 3 |
| 44 | 3 | inventory_mismatch SKU-D@MAIN, price_variance PO-00016, receipt_without_po GRN-99999/SKU-D | 3 |

*The generator plants an unmatched goods receipt and an over-billed supplier invoice in every company. Extra errors are consequences of an injected defect elsewhere in the books (for example an over-receipt also breaks the stock roll-forward).*

**C2 replenishment evidence for the product whose stock count was altered**

| Seed | SKU | Data | Reconciliation gate | Stock gate | Readiness | Action | Stock: count / roll-forward |
|---|---|---|---|---|---|---|---|
| 42 | SKU-F | clean | PASS | PASS (declared) | READY | PROCEED | 195 |
| 42 | SKU-F | injected | PASS | WARN (disputed) | CONDITIONAL | CONSERVATIVE_ALTERNATIVES | 220 / 195 |
| 42 | SKU-F | after late change | FAIL | WARN (disputed) | INSUFFICIENT | REQUEST_INFORMATION | 220 / 195 |
| 43 | SKU-H | clean | PASS | PASS (declared) | READY | PROCEED | 173 |
| 43 | SKU-H | injected | PASS | WARN (disputed) | CONDITIONAL | CONSERVATIVE_ALTERNATIVES | 198 / 173 |
| 43 | SKU-H | after late change | FAIL | WARN (disputed) | INSUFFICIENT | REQUEST_INFORMATION | 198 / 173 |
| 44 | SKU-D | clean | PASS | WARN (disputed) | CONDITIONAL | CONSERVATIVE_ALTERNATIVES | 428 / 468 |
| 44 | SKU-D | injected | PASS | WARN (disputed) | CONDITIONAL | CONSERVATIVE_ALTERNATIVES | 453 / 468 |
| 44 | SKU-D | after late change | FAIL | WARN (disputed) | INSUFFICIENT | REQUEST_INFORMATION | 453 / 468 |

*Without C1 a planner would take the altered count as the stock position; with C1 the count is shown as disputed next to the roll-forward value, and a change after reconciliation blocks the decision.*

*Findings:*

* C1 detected 30/30 injected defects above tolerance with the exact code and object; the 0.3 % invoice variance was detected in 0/3 companies (it is inside the 0.5 % matching tolerance by design).
* The altered stock count was flagged as disputed by C2 in 3/3 companies.
* Committing data after reconciliation made the evidence INSUFFICIENT in 3/3 companies (the reconciliation gate fails until reconciliation is re-run).
* Without C1 (ablation) none of these checks exist: detection is zero by construction and the planner reads the altered count as true.

*Limitations:*

* Each defect is injected once per company, at a single magnitude, on synthetic data with a clean structure; real data has noisier baselines and more ambiguous cases.
* Detection is scored on exact code and object; near-misses (a related code on a related object) count as misses.
* The injected defect classes are the ones the C1 rules were written for, so high detection is expected; the experiment shows the rules work end to end through ingestion, not that they find unknown defect types.

## E3 — Cross-product intervention (spillovers)

*Question:* Does portfolio evaluation capture the net category impact better than a single-item scenario?

*Data label:* `SIMULATED_ON_SYNTHETIC_DATA`

*Runtime:* 440.5 s. *Parameters:* `{"effect_grid": {"target": [0.15, 0.45], "substitute": [-0.4, -0.15, 0.0], "complement": [0.0, 0.3]}, "seeds": [31, 32, 33], "stores": 40, "weeks": 52, "confounding": 1.0, "discount": 0.1, "decision_rule": "promote if median net margin change > 0", "unit": "margin change per store-week"}`

**Net category margin change: error and decision quality over 36 cases**

| Policy | Abs. error of net margin change | Correct promote / don't promote | Decision regret |
|---|---|---|---|
| Single-item, naive | 798.4 [654.4, 942.5] | 25 % [14 %, 41 %] | 388.9 [253.5, 524.4] |
| Single-item, double ML (no spillovers) | 354.7 [253.5, 455.9] | 75 % [59 %, 86 %] | 88.5 [22.9, 154.2] |
| Portfolio, naive | 1,626 [1,539, 1,713] | 25 % [14 %, 41 %] | 388.9 [253.5, 524.4] |
| NexusIQ portfolio (double ML, C3) | 36.6 [27.2, 46.1] | 97 % [86 %, 100 %] | 0.7 [-0.7, 2.0] |

*Margin change per store-week, in currency units. Regret is the true net change forgone or incurred by a wrong decision (0 when correct).*

**Spillover estimates (cases with a non-zero true spillover for the sign)**

| Product | Estimator | Sign correct | 95 % CI covers the truth |
|---|---|---|---|
| substitute | naive | 50 % [31 %, 69 %] | 0 % [0 %, 10 %] |
| substitute | dml | 100 % [86 %, 100 %] | 56 % [40 %, 70 %] |
| complement | naive | 100 % [82 %, 100 %] | 0 % [0 %, 10 %] |
| complement | dml | 100 % [82 %, 100 %] | 100 % [90 %, 100 %] |

**Per case: true and estimated net margin change (✗ = wrong decision)**

| Effects target / substitute / complement | Seed | True | Single-item, naive | Single-item, double ML (no spillovers) | Portfolio, naive | NexusIQ portfolio (double ML, C3) |
|---|---|---|---|---|---|---|
| +15% / -40% / +0% | 31 | -1,211.4 | 66.6 ✗ | -373.6 | 2.0 ✗ | -1,217.2 |
| +15% / -40% / +0% | 32 | -1,300.1 | 250.4 ✗ | -365.0 | 416.9 ✗ | -1,196.6 |
| +15% / -40% / +0% | 33 | -1,249.8 | 133.5 ✗ | -390.8 | 116.6 ✗ | -1,229.8 |
| +15% / -40% / +30% | 31 | -877.7 | 66.6 ✗ | -373.6 | 405.2 ✗ | -893.6 |
| +15% / -40% / +30% | 32 | -943.0 | 250.4 ✗ | -365.0 | 860.4 ✗ | -856.3 |
| +15% / -40% / +30% | 33 | -905.5 | 133.5 ✗ | -390.8 | 533.2 ✗ | -898.2 |
| +15% / -15% / +0% | 31 | -675.0 | 66.6 ✗ | -373.6 | 650.2 ✗ | -698.5 |
| +15% / -15% / +0% | 32 | -726.0 | 250.4 ✗ | -365.0 | 1,132.8 ✗ | -647.8 |
| +15% / -15% / +0% | 33 | -697.3 | 133.5 ✗ | -390.8 | 787.6 ✗ | -692.8 |
| +15% / -15% / +30% | 31 | -341.3 | 66.6 ✗ | -373.6 | 1,053.6 ✗ | -374.8 |
| +15% / -15% / +30% | 32 | -368.8 | 250.4 ✗ | -365.0 | 1,576.5 ✗ | -307.3 |
| +15% / -15% / +30% | 33 | -352.9 | 133.5 ✗ | -390.8 | 1,204.4 ✗ | -361.2 |
| +15% / +0% / +0% | 31 | -353.2 | 66.6 ✗ | -373.6 | 1,039.4 ✗ | -384.5 |
| +15% / +0% / +0% | 32 | -381.5 | 250.4 ✗ | -365.0 | 1,562.7 ✗ | -319.8 |
| +15% / +0% / +0% | 33 | -365.7 | 133.5 ✗ | -390.8 | 1,190.6 ✗ | -372.8 |
| +15% / +0% / +30% | 31 | -19.6 | 66.6 ✗ | -373.6 | 1,443.2 ✗ | -60.9 |
| +15% / +0% / +30% | 32 | -24.4 | 250.4 ✗ | -365.0 | 2,006.2 ✗ | 20.6 ✗ |
| +15% / +0% / +30% | 33 | -21.4 | 133.5 ✗ | -390.8 | 1,607.2 ✗ | -41.1 |
| +45% / -40% / +0% | 31 | -632.2 | 726.0 ✗ | 194.5 ✗ | 661.5 ✗ | -649.1 |
| +45% / -40% / +0% | 32 | -677.2 | 985.3 ✗ | 248.5 ✗ | 1,151.7 ✗ | -583.1 |
| +45% / -40% / +0% | 33 | -652.5 | 823.3 ✗ | 201.8 ✗ | 806.8 ✗ | -637.1 |
| +45% / -40% / +30% | 31 | -298.6 | 726.0 ✗ | 194.5 ✗ | 1,065.2 ✗ | -325.5 |
| +45% / -40% / +30% | 32 | -320.1 | 985.3 ✗ | 248.5 ✗ | 1,596.2 ✗ | -242.9 |
| +45% / -40% / +30% | 33 | -308.2 | 823.3 ✗ | 201.8 ✗ | 1,223.7 ✗ | -305.7 |
| +45% / -15% / +0% | 31 | -95.8 | 726.0 ✗ | 194.5 ✗ | 1,309.8 ✗ | -130.3 |
| +45% / -15% / +0% | 32 | -103.0 | 985.3 ✗ | 248.5 ✗ | 1,868.4 ✗ | -34.2 |
| +45% / -15% / +0% | 33 | -100.0 | 823.3 ✗ | 201.8 ✗ | 1,478.0 ✗ | -100.2 |
| +45% / -15% / +30% | 31 | 237.8 | 726.0 | 194.5 | 1,713.7 | 193.2 |
| +45% / -15% / +30% | 32 | 254.1 | 985.3 | 248.5 | 2,312.3 | 306.0 |
| +45% / -15% / +30% | 33 | 244.3 | 823.3 | 201.8 | 1,894.7 | 231.3 |
| +45% / +0% / +0% | 31 | 225.9 | 726.0 | 194.5 | 1,699.3 | 183.7 |
| +45% / +0% / +0% | 32 | 241.4 | 985.3 | 248.5 | 2,297.7 | 293.7 |
| +45% / +0% / +0% | 33 | 231.6 | 823.3 | 201.8 | 1,880.8 | 220.0 |
| +45% / +0% / +30% | 31 | 559.6 | 726.0 | 194.5 | 2,102.7 | 507.2 |
| +45% / +0% / +30% | 32 | 598.6 | 985.3 | 248.5 | 2,741.7 | 634.0 |
| +45% / +0% / +30% | 33 | 575.9 | 823.3 | 201.8 | 2,297.2 | 551.5 |

*Findings:*

* Correct promotion decisions: Single-item, naive 9/36; Single-item, double ML (no spillovers) 27/36; Portfolio, naive 9/36; NexusIQ portfolio (double ML, C3) 35/36.
* Ablation 'no causal spillover estimation' is the single-item double-ML policy: it ignores the substitute's lost margin and the complement's gain.

*Limitations:*

* The structural causal model is synthetic with all confounders observed; the double-ML advantage over naive estimates depends on that.
* Effects are treated as independent in the margin Monte Carlo (as in the product).
* One target, one substitute and one complement; no cross-store interference.

## E4 — Cash-constrained replenishment

*Question:* Do plans keep the minimum cash reserve while meeting service goals?

*Data label:* `SIMULATED_ON_SYNTHETIC_DATA`

*Runtime:* 259.3 s. *Parameters:* `{"grid": {"cash_level": [0.4, 0.8, 1.4], "payables": [0.0, 0.6], "timing": [["favourable", 7, 1.5], ["unfavourable", 21, 0.5]]}, "seeds": [11, 12, 13], "runs_per_world": 8, "items": 4, "horizon_days": 28, "scenario": "base (Poisson demand noise only)"}`

**All 36 worlds: mean over worlds (95 % CI)**

| Policy | Utility | Regret vs best policy | Worlds with any breach | Share of runs breaching | Mean largest shortfall below reserve | Fill rate | Mean profit |
|---|---|---|---|---|---|---|---|
| B0 Traditional BI (no recommendation) | 42,649 [21,983, 63,316] | 73,611 [63,799, 83,423] | 17 % [8 %, 32 %] | 17 % [4 %, 29 %] | 4,091 [52, 8,130] | 20.1 % [19.0 %, 21.2 %] | 63,103 |
| B1 Predictive only (forecast order-up-to) | 35,306 [-36,151, 106,763] | 80,954 [27,812, 134,096] | 39 % [25 %, 55 %] | 39 % [22 %, 56 %] | 19,853 [5,369, 34,338] | 97.1 % [96.7 %, 97.5 %] | 134,574 |
| B2 Rule-based (reorder point) | -120,728 [-253,287, 11,831] | 236,989 [116,756, 357,222] | 50 % [34 %, 66 %] | 50 % [33 %, 67 %] | 52,511 [25,352, 79,670] | 98.1 % [97.8 %, 98.4 %] | 141,827 |
| B3 Predict-then-optimise (no ledger flows) | 32,258 [-31,440, 95,956] | 84,002 [31,527, 136,478] | 36 % [22 %, 52 %] | 36 % [20 %, 53 %] | 22,018 [9,224, 34,811] | 96.7 % [95.9 %, 97.5 %] | 142,346 |
| B4 Process-only optimiser (no financial constraints) | -148,552 [-284,747, -12,358] | 264,813 [141,499, 388,127] | 58 % [42 %, 73 %] | 58 % [41 %, 74 %] | 58,755 [31,009, 86,500] | 97.8 % [97.4 %, 98.2 %] | 145,220 |
| NexusIQ full (reconciled cash state) | 116,145 [88,697, 143,593] | 116 [-57, 288] | 44 % [30 %, 60 %] | 30 % [16 %, 43 %] | 4,334 [320, 8,348] | 92.7 % [88.8 %, 96.5 %] | 137,816 |

*Utility = simulated profit − 5 × the largest shortfall below the cash reserve. Regret is measured against the best of these six policies in each world, not against a proven optimum.*

**Split by whether NexusIQ found a feasible plan**

| Policy | Breach rate, feasible worlds (n=28) | Fill rate, feasible worlds | Breach rate, worlds NexusIQ declared infeasible (n=8) |
|---|---|---|---|
| B0 Traditional BI (no recommendation) | 0 % [0 %, 12 %] | 19.9 % [18.7 %, 21.2 %] | 75 % [41 %, 93 %] |
| B1 Predictive only (forecast order-up-to) | 21 % [10 %, 40 %] | 97.2 % [96.7 %, 97.6 %] | 100 % [68 %, 100 %] |
| B2 Rule-based (reorder point) | 36 % [21 %, 54 %] | 98.1 % [97.8 %, 98.5 %] | 100 % [68 %, 100 %] |
| B3 Predict-then-optimise (no ledger flows) | 18 % [8 %, 36 %] | 97.1 % [96.3 %, 98.0 %] | 100 % [68 %, 100 %] |
| B4 Process-only optimiser (no financial constraints) | 46 % [30 %, 64 %] | 97.8 % [97.3 %, 98.3 %] | 100 % [68 %, 100 %] |
| NexusIQ full (reconciled cash state) | 29 % [15 %, 47 %] | 97.4 % [96.9 %, 97.9 %] | 100 % [68 %, 100 %] |

*A breach in a feasible world can still come from demand noise: the plan is optimised on the forecast.*

**Paired utility difference over the same worlds**

| Comparison | Mean difference (95 % CI) | Wins/losses/ties | Wilcoxon p |
|---|---|---|---|
| NexusIQ − B0 | 73,495 [63,692, 83,298] | 36/0/0 | 0.0000 |
| NexusIQ − B1 | 80,839 [27,677, 134,000] | 35/1/0 | 0.0000 |
| NexusIQ − B2 | 236,873 [116,636, 357,110] | 36/0/0 | 0.0000 |
| NexusIQ − B3 | 83,887 [31,395, 136,378] | 21/1/14 | 0.0000 |
| NexusIQ − B4 | 264,697 [141,391, 388,004] | 20/0/16 | 0.0000 |

**Breach rate by cash level and timing**

| Condition | Worlds | B2 | B3 | B4 | NexusIQ | NexusIQ infeasible |
|---|---|---|---|---|---|---|
| cash ×0.4, favourable timing | 6 | 50 % | 50 % | 67 % | 50 % | 2 |
| cash ×0.4, unfavourable timing | 6 | 100 % | 50 % | 100 % | 100 % | 3 |
| cash ×0.8, favourable timing | 6 | 0 % | 17 % | 17 % | 0 % | 0 |
| cash ×0.8, unfavourable timing | 6 | 100 % | 50 % | 100 % | 67 % | 3 |
| cash ×1.4, favourable timing | 6 | 0 % | 0 % | 0 % | 0 % | 0 |
| cash ×1.4, unfavourable timing | 6 | 50 % | 50 % | 67 % | 50 % | 0 |

*Findings:*

* NexusIQ breached the reserve in 16/36 worlds; B3 (optimiser without ledger payables and receivables) in 13/36.
* NexusIQ declared 8 world(s) infeasible; in 6 of them every policy, including placing no orders, breached the reserve, so the infeasibility was inherent.
* Breach severity: mean largest shortfall 4,334 for NexusIQ vs 22,018 for B3 and 52,511 for B2.
* In worlds NexusIQ found feasible it still breached in 8/28: the plan is optimised on the forecast and runs cash close to the reserve, so demand noise can push it below. This is a negative result for the deterministic plan; the cash-conservative alternative or a buffer trades margin for safety.
* Ablation 'no financial reconciliation graph' is B3: same optimiser, without the ledger's scheduled cash flows.

*Limitations:*

* Worlds are synthetic (4 products, 28 days, Poisson demand at the forecast rate); the forecast is unbiased by construction, which favours every forecast-driven policy equally.
* B0 is scored as 'no new orders' because descriptive BI produces no order recommendation.
* Regret is relative to the best of the compared policies, not to the true optimum under uncertainty.

## E5 — Execution disruption and replanning

*Question:* Does replanning improve plan feasibility and utility when execution deviates?

*Data label:* `SIMULATED_ON_SYNTHETIC_DATA`

*Runtime:* 48.4 s. *Parameters:* `{"seeds": [21, 22, 23, 24, 25, 26], "runs_per_scenario": 5, "scenarios": ["base", "supplier_delay", "partial_delivery", "order_rejected", "late_collection", "demand_surge", "combined", "random_mix"], "cash_level": 1.0, "payables": 0.4, "items": 4, "horizon_days": 28, "replanning": "up to 3 replans per run, CP-SAT work limit 3 per replan (C4 simulator)"}`

**NexusIQ plan: as planned vs with replanning (paired, same draws)**

| Scenario | Worlds | Fill as planned | Fill replanned | Runs breaching reserve | Utility gain from replanning (95 % CI) | Replans per run |
|---|---|---|---|---|---|---|
| base | 6 | 96.5 % [93.2 %, 99.9 %] | 96.5 % [93.2 %, 99.9 %] | 33 % → 33 % | 0 [0, 0] | 0.0 |
| supplier_delay | 6 | 73.1 % [69.1 %, 77.1 %] | 73.4 % [69.3 %, 77.5 %] | 0 % → 0 % | -1,410 [-2,119, -701] | 1.0 |
| partial_delivery | 6 | 80.6 % [77.1 %, 84.0 %] | 93.9 % [88.6 %, 99.2 %] | 0 % → 0 % | 15,259 [7,945, 22,572] | 2.7 |
| order_rejected | 6 | 78.3 % [72.0 %, 84.6 %] | 95.6 % [92.3 %, 99.0 %] | 23 % → 13 % | 21,600 [5,180, 38,020] | 1.0 |
| late_collection | 6 | 96.5 % [93.2 %, 99.9 %] | 95.5 % [91.3 %, 99.8 %] | 100 % → 100 % | 130,709 [-164, 261,581] | 3.0 |
| demand_surge | 6 | 89.0 % [85.1 %, 92.9 %] | 92.9 % [89.7 %, 96.2 %] | 0 % → 0 % | 4,414 [856, 7,972] | 1.2 |
| combined | 6 | 68.4 % [64.1 %, 72.7 %] | 70.5 % [66.4 %, 74.6 %] | 100 % → 100 % | -20,143 [-68,694, 28,409] | 3.0 |
| random_mix | 6 | 86.8 % [81.6 %, 92.0 %] | 89.9 % [85.7 %, 94.1 %] | 33 % → 40 % | 1,917 [-2,258, 6,092] | 1.7 |

*Utility = simulated profit − 5 × the largest shortfall below the cash reserve.*

**NexusIQ with replanning vs B2 reorder-point rule**

| Scenario | B2 fill | B2 runs breaching | NexusIQ − B2 utility (95 % CI) | Wins/losses/ties |
|---|---|---|---|---|
| base | 97.0 % [94.0 %, 100.0 %] | 50 % | 82,478 [-29,584, 194,539] | 6/0/0 |
| supplier_delay | 78.2 % [71.7 %, 84.7 %] | 13 % | -6,079 [-13,138, 980] | 1/5/0 |
| partial_delivery | 91.1 % [86.3 %, 95.9 %] | 0 % | 2,776 [-228, 5,781] | 5/1/0 |
| order_rejected | 83.5 % [78.2 %, 88.7 %] | 27 % | 46,093 [-28,230, 120,416] | 6/0/0 |
| late_collection | 97.0 % [94.0 %, 100.0 %] | 100 % | 161,357 [14,875, 307,840] | 5/1/0 |
| demand_surge | 95.5 % [92.1 %, 98.9 %] | 50 % | 66,775 [-33,600, 167,150] | 3/3/0 |
| combined | 75.0 % [69.1 %, 81.0 %] | 100 % | 60,900 [-89,860, 211,660] | 4/2/0 |
| random_mix | 90.6 % [86.4 %, 94.8 %] | 50 % | 56,931 [-19,058, 132,920] | 5/1/0 |

*Findings:*

* Across all 48 world-scenario cells, replanning changed utility by 19,043 [976, 37,110] (wins/losses/ties 30/12/6).
* Cells with no reserve breach in any run: 27/48 as planned, 26/48 with replanning.
* Replanning lowered utility in 12 cell(s): combined, demand_surge, late_collection, random_mix, supplier_delay.

*Limitations:*

* Replanning sees the realised state with no information delay and replans at most three times.
* Disruption magnitudes are fixed scenario parameters, not estimated from data.
* Few runs per cell; the unit of analysis for confidence intervals is the world, not the run.

## E6 — Outcome verification

*Question:* Does the decision ledger record and assess outcomes accurately?

*Data label:* `SIMULATED_ON_SYNTHETIC_DATA`

*Runtime:* 14.0 s. *Parameters:* `{"part_a": {"seeds": [61, 62, 63, 64, 65], "replications": 10, "scenarios": ["base", "combined", "random_mix"], "runs_per_estimate": 20, "truth_runs": 400, "decision": "NexusIQ recommended plan", "baseline": "B2 reorder point"}, "part_b": {"record_value_trials": 40, "database": "temporary SQLite; tampering by direct SQL"}}`

**Policy-value estimate (decision − baseline profit) from 20-run C5 evaluations**

| Scenario | Estimates | 'True' difference (400 runs) | Abs. error | 95 % CI covers truth | Sign correct | CI width |
|---|---|---|---|---|---|---|
| base | 50 | 3,599 [3,532, 3,667] | 37 [20, 53] | 92 % [81 %, 97 %] | 100 % [93 %, 100 %] | 196 [129, 264] |
| combined | 50 | 220 [-558, 998] | 83 [55, 112] | 92 % [81 %, 97 %] | 100 % [93 %, 100 %] | 333 [251, 416] |
| random_mix | 50 | 2,935 [2,688, 3,182] | 916 [688, 1,145] | 94 % [84 %, 98 %] | 96 % [87 %, 99 %] | 4,106 [3,630, 4,582] |

*The truth is itself a 400-run estimate, so coverage below 95 % can partly reflect its own noise. Where both policies serve all demand the difference is nearly deterministic and the interval is very narrow.*

**Prediction error of the plan (deterministic prediction vs 400-run mean)**

| Scenario | Worlds | Profit error (relative) | Fill-rate error (points) |
|---|---|---|---|
| base | 5 | -0.3 % [-0.5 %, -0.1 %] | -0.3 % [-0.4 %, -0.1 %] |
| combined | 5 | -12.9 % [-14.3 %, -11.5 %] | -26.6 % [-27.5 %, -25.6 %] |
| random_mix | 5 | -7.4 % [-8.3 %, -6.5 %] | -8.1 % [-8.4 %, -7.7 %] |

**Tampering by direct SQL: detection by DAR verification**

| Tampering | Trials | Detected | Failing check |
|---|---|---|---|
| approval_actor_role | 10 | 100 % [72 %, 100 %] | approval_chain |
| approval_comment | 10 | 100 % [72 %, 100 %] | approval_chain |
| approval_delete_last | 10 | 100 % [72 %, 100 %] | approval_chain |
| cited_plan | 10 | 100 % [72 %, 100 %] | artifacts |
| cited_stress_run | 10 | 100 % [72 %, 100 %] | artifacts |
| execution_delete_last | 10 | 100 % [72 %, 100 %] | execution_chain |
| execution_delete_last_and_reanchor | 10 | 0 % [0 %, 28 %] | — |
| execution_delete_middle | 10 | 100 % [72 %, 100 %] | execution_chain |
| execution_quantity | 10 | 100 % [72 %, 100 %] | execution_chain |
| record_value | 40 | 100 % [91 %, 100 %] | record_hash |

*Without decision provenance (ablation) there is no hash to check, so detection is zero by construction.*

**Record completeness and replay determinism**

| Property | Result |
|---|---|
| section 'plan' present | yes |
| section 'evidence' present | yes |
| section 'stress' present | yes |
| section 'data' present | yes |
| section 'artifacts' present | yes |
| section 'labels' present | yes |
| section 'caveats' present | yes |
| identical outcome hashes for an identical replay request | 1 distinct hash(es) over 2 runs |
| untouched record verifies | yes |

*Findings:*

* The C5 20-run interval covered the 400-run difference in 139/150 estimates.
* Tampering detected in 100/100 edits of the record, cited artifacts or trail entries.
* Deleting the newest trail entry was detected in 20/20 trials, through the chain anchor (head hash and length) kept on the decision row. Before the anchor was added (first M8 run) this was 0/20.
* Deleting the newest entry and also moving the anchor back to match was detected in 0/10 trials: an attacker who can rewrite both tables consistently is not caught inside the database. Only a copy of the anchor held outside it (for example an exported DAR) would show it.

*Limitations:*

* Outcomes are simulated on synthetic worlds; observed outcomes on real data cannot be scored against a known truth.
* Tampering is simulated inside one database; an attacker who can also rewrite hashes consistently is out of scope without an external anchor.

## E7 — Replenishment backtest on real demand

*Question:* Played against the demand that really happened, do NexusIQ plans beat the baselines and keep the cash reserve?

*Data label:* `REAL_DEMAND_AND_PRICES__ASSUMED_COSTS_AND_CASH`

*Runtime:* 37.6 s. *Parameters:* `{"datasets": ["online_retail_ii_completed", "m5_completed"], "history_days": 56, "horizon_days": 28, "origin_step_days": 28, "product_groups": 5, "cash_levels": {"tight": 0.4}, "order_cost_per_line": "app default for the currency"}`

**Online Retail II (UK wholesaler, GBP): policies on real demand (35 cells = origins x product groups)**

| Policy | Utility | Profit | Fill rate | Cells breaching reserve | Mean largest shortfall |
|---|---|---|---|---|---|
| B0 Traditional BI (no recommendation) | 12,059 [10,923, 13,195] | 12,059 [10,923, 13,195] | 42.3 % [38.5 %, 46.2 %] | 0 % [0 %, 10 %] | 0 |
| B1 Predictive only (forecast order-up-to) | 14,166 [12,851, 15,481] | 14,166 [12,851, 15,481] | 70.4 % [65.2 %, 75.7 %] | 0 % [0 %, 10 %] | 0 |
| B2 Rule-based (reorder point) | 14,708 [13,338, 16,078] | 14,708 [13,338, 16,078] | 77.1 % [71.6 %, 82.5 %] | 0 % [0 %, 10 %] | 0 |
| B4 Process-only optimiser (no financial constraints) | 14,457 [13,132, 15,782] | 14,457 [13,132, 15,782] | 73.7 % [68.4 %, 79.0 %] | 0 % [0 %, 10 %] | 0 |
| NexusIQ full (reconciled cash state) | 14,443 [13,116, 15,770] | 14,443 [13,116, 15,770] | 73.5 % [68.2 %, 78.7 %] | 0 % [0 %, 10 %] | 0 |

*Utility = profit - 5 x largest shortfall below the reserve. Profit uses assumed costs.*

**M5 Walmart store CA_1, FOODS_3 (USD): policies on real demand (35 cells = origins x product groups)**

| Policy | Utility | Profit | Fill rate | Cells breaching reserve | Mean largest shortfall |
|---|---|---|---|---|---|
| B0 Traditional BI (no recommendation) | 4,487 [4,156, 4,819] | 4,487 [4,156, 4,819] | 50.7 % [48.8 %, 52.6 %] | 0 % [0 %, 10 %] | 0 |
| B1 Predictive only (forecast order-up-to) | 5,054 [4,679, 5,429] | 5,054 [4,679, 5,429] | 87.2 % [85.0 %, 89.3 %] | 0 % [0 %, 10 %] | 0 |
| B2 Rule-based (reorder point) | 5,203 [4,821, 5,586] | 5,203 [4,821, 5,586] | 90.9 % [89.1 %, 92.7 %] | 0 % [0 %, 10 %] | 0 |
| B4 Process-only optimiser (no financial constraints) | 5,210 [4,834, 5,586] | 5,210 [4,834, 5,586] | 89.1 % [87.3 %, 91.0 %] | 0 % [0 %, 10 %] | 0 |
| NexusIQ full (reconciled cash state) | 5,212 [4,836, 5,587] | 5,212 [4,836, 5,587] | 89.2 % [87.3 %, 91.1 %] | 0 % [0 %, 10 %] | 0 |

*Utility = profit - 5 x largest shortfall below the reserve. Profit uses assumed costs.*

**Paired utility difference on real demand**

| Data | Comparison | Cash | Mean [95 % CI] | Wins/losses/ties | Wilcoxon p |
|---|---|---|---|---|---|
| Online Retail II (UK wholesaler, GBP) | NexusIQ - B2 | tight | -265 [-381, -150] | 9/26/0 | 0.000 |
| Online Retail II (UK wholesaler, GBP) | NexusIQ - B1 | tight | 277 [190, 364] | 32/3/0 | 0.000 |
| Online Retail II (UK wholesaler, GBP) | NexusIQ - B4 | tight | -14 [-40, 12] | 10/16/9 | 0.261 |
| M5 Walmart store CA_1, FOODS_3 (USD) | NexusIQ - B2 | tight | 8 [-17, 33] | 26/9/0 | 0.021 |
| M5 Walmart store CA_1, FOODS_3 (USD) | NexusIQ - B1 | tight | 158 [136, 180] | 35/0/0 | 0.000 |
| M5 Walmart store CA_1, FOODS_3 (USD) | NexusIQ - B4 | tight | 2 [-0, 4] | 7/13/15 | 0.399 |

*Findings:*

* Online Retail II (UK wholesaler, GBP): NexusIQ utility minus the reorder-point rule (B2) averaged -265 [-381, -150] per cell (9 wins, 26 losses). NexusIQ breached the reserve in 0/35 cells. The 8-week mean forecast had a weighted absolute error of 41% over 28 days.
* M5 Walmart store CA_1, FOODS_3 (USD): NexusIQ utility minus the reorder-point rule (B2) averaged 8 [-17, 33] per cell (26 wins, 9 losses). NexusIQ breached the reserve in 0/35 cells. The 8-week mean forecast had a weighted absolute error of 23% over 28 days.
* No policy breached the cash reserve in any cell, including B4, which ignores cash: with the assumed 30-60 day supplier terms almost no purchase is paid inside the 28-day horizon, so the cash constraint did not bind and E7 says nothing about liquidity (E4 does).

*Limitations:*

* Demand and selling prices are real; unit costs, lead times, payment terms, opening stock and cash are assumptions (docs/DATASETS.md), so profits are not the real firms' profits.
* Plans are played once against the realised demand (no noise draws): one history per origin. Origins 28 days apart overlap in their 8-week history, so cells are not fully independent.
* Lost sales are counted when the plan's stock runs out; the real firms did ship those orders.
* Admin cost per order line is the app's default for the currency (GBP 10, USD 12), an assumption; it trades off order frequency against stock.
* B3 is omitted: without real open payables and receivables it is identical to NexusIQ here.

## E8 — Purchase-to-pay conformance on a real ERP log (BPI Challenge 2019)

*Question:* On a real purchasing log, what does process reconstruction find, and how do its conformance flags compare with each item's own matching policy?

*Data label:* `REAL_DATA`

*Runtime:* 34.9 s. *Parameters:* `{"sample": "every 50th purchase-order item (adapter default)", "scale": "full"}`

**Process reconstruction (NexusIQ C1 on the real log)**

| Measure | Value |
|---|---|
| Purchase-order items (cases) | 5,035 |
| Events | 30,693 |
| Events carrying a matching policy | 30,693 |
| Distinct activities | 33 |
| Variants (PM4Py) | 660 |
| Cases covered by the 10 most frequent variants | 60.3 % |
| Cases ending with payment (Clear Invoice) | 3,639 |
| Median case duration (days) | 63.7 |
| Load through the ingestion pipeline (s) | 24.2 |
| Reconstruction and conformance (s) | 6.2 |
| Peak process memory (MB) | 448 |
| Rows rejected on load | 0 |

**Invoice before goods receipt, by the item's matching policy**

| Item category | Items | Invoice recorded before GR (from the log) | Flagged 'invoice before GR', single reference process | Flagged 'invoice before GR', policy-aware | Real violations under the item's policy |
|---|---|---|---|---|---|
| 2-way match | 21 | 61.9 % [40.9 %, 79.2 %] | 61.9 % [40.9 %, 79.2 %] | 0.0 % [0.0 %, 15.5 %] | 0 |
| 3-way match, invoice after GR | 314 | 0.0 % [0.0 %, 1.2 %] | 0.0 % [0.0 %, 1.2 %] | 0.0 % [0.0 %, 1.2 %] | 0 |
| 3-way match, invoice before GR | 4400 | 7.6 % [6.8 %, 8.4 %] | 7.6 % [6.8 %, 8.4 %] | 0.0 % [0.0 %, 0.1 %] | 11 |
| Consignment | 300 | 0.0 % [0.0 %, 1.3 %] | 0.0 % [0.0 %, 1.3 %] | 0.0 % [0.0 %, 1.3 %] | 0 |

*Real violations: invoice before GR for 'invoice after GR' items; clearing before GR for 'invoice before GR' items.*

**NexusIQ flags against the items' own policies (ablation: without the policy)**

| Rule set | Items flagged | Real violations flagged | Flags that are not violations | Missed | Recall | Precision |
|---|---|---|---|---|---|---|
| Single reference process, all rules | 354 | 11 | 343 | 0 | 100.0 % [74.1 %, 100.0 %] | 3.1 % [1.7 %, 5.5 %] |
| Policy-aware, all rules | 12 | 11 | 1 | 0 | 100.0 % [74.1 %, 100.0 %] | 91.7 % [64.6 %, 98.5 %] |
| Single reference process, goods-receipt order rules | 346 | 4 | 342 | 7 | 36.4 % [15.2 %, 64.6 %] | 1.2 % [0.5 %, 2.9 %] |
| Policy-aware, goods-receipt order rules | 11 | 11 | 0 | 0 | 100.0 % [74.1 %, 100.0 %] | 100.0 % [74.1 %, 100.0 %] |

*Goods-receipt order rules: invoice before GR and payment before GR, the two the policies define. 'All rules' adds order creation before receipt or invoice, and invoice before payment.*

**Policy-aware flags outside the policies' own definition of a violation**

| Rule | Items |
|---|---|
| Pay Supplier Invoice before or without Receive Supplier Invoice | 1 |

*These are departures from the policy's order that the 'real violation' reading above does not count, for example an invoice cleared without a recorded invoice receipt.*

*Findings:*

* NexusIQ reconstructed 5,035 real purchase-order items into 660 variants, recognising the SAP activity names through aliases.
* Checked against each item's own matching policy, C1 flagged 11/11 real violations (recall 100 %) and 91.7 % of its 12 flagged items are real violations, against 3.1 % of 354 with the single reference process. The flags that were wrong only because the company allows the invoice before the goods receipt are gone. This gain is largely by construction: C1's policy rules and the reference above encode the same reading of the item categories, so the experiment shows that C1 applies a stated policy correctly on a real log, not that the reading is the right one.
* Counting only the two rules the policies define (invoice before GR, payment before GR), recall is 11/11 and precision 100.0 %; the remaining policy-aware flags are other order departures (listed above), which are anomalies worth review but not the violations this reference counts.

*Limitations:*

* A deterministic sample (every 50th item) of the 251,734 items, not the full log.
* Item categories describe the intended policy; the 'real violation' rules above are our reading of the BPI 2019 documentation, applied to first occurrences of each activity. The policy rules in C1 encode the same reading, so this measures how well C1 applies a known policy, not whether the reading is right.
* Amounts are not in the converted log, so value-based checks (price and quantity matching) are not tested.

## E9 — Price-cut effects on real sales

*Question:* On real price variation, do C3 estimates pass their own checks and show the expected sign?

*Data label:* `REAL_DATA__NO_GROUND_TRUTH`

*Runtime:* 80.7 s. *Parameters:* `{"products_per_dataset": 10, "price_cut_threshold": 0.05, "adjustment": ["weekday", "trend"]}`

**C3 on real price cuts (target product, double ML)**

| Data | Products | Placebo test passed | Overlap passed | Would be CAUSAL if confirmed | Price cut raises own sales | 95 % CI excludes 0 | Effect / baseline sales | |naive - DML| / baseline |
|---|---|---|---|---|---|---|---|---|
| M5 Walmart CA_1 FOODS_3 (weekly shelf prices) | 1 | 100 % [21 %, 100 %] | 0 % [0 %, 79 %] | 0 % [0 %, 79 %] | 100 % [21 %, 100 %] | 0 % [0 %, 79 %] | 95 % [95 %, 95 %] | 16 % [16 %, 16 %] |
| Online Retail II (per-order wholesale prices) | 10 | 100 % [72 %, 100 %] | 100 % [72 %, 100 %] | 100 % [72 %, 100 %] | 100 % [72 %, 100 %] | 100 % [72 %, 100 %] | 435 % [247 %, 623 %] | 34 % [14 %, 53 %] |

*No ground truth: these are checks of behaviour. Products are the app's own candidates.*

**Per product**

| Data | SKU | Price-cut days | Mean cut | Placebo | Overlap | DML effect, units/day [95 % CI] | Naive | Baseline units/day | App label |
|---|---|---|---|---|---|---|---|---|---|
| m5 | FOODS_3_592 | 59 | 7 % | pass | fail | 3.78 [-4.07, 11.62] | 3.15 | 3.97 | PREDICTIVE_ESTIMATE |
| online | 22178 | 102 | 13 % | pass | pass | 56.66 [13.95, 99.37] | 41.08 | 50.01 | PREDICTIVE_ESTIMATE |
| online | 85099B | 91 | 10 % | pass | pass | 167.95 [123.17, 212.73] | 183.15 | 71.31 | PREDICTIVE_ESTIMATE |
| online | 22423 | 87 | 10 % | pass | pass | 28.67 [19.14, 38.21] | 34.59 | 21.60 | PREDICTIVE_ESTIMATE |
| online | 85099F | 68 | 12 % | pass | pass | 105.99 [75.28, 136.70] | 98.37 | 15.81 | PREDICTIVE_ESTIMATE |
| online | 22386 | 64 | 11 % | pass | pass | 125.16 [90.99, 159.34] | 120.69 | 32.40 | PREDICTIVE_ESTIMATE |
| online | 21137 | 62 | 9 % | pass | pass | 50.75 [33.54, 67.95] | 48.91 | 5.61 | PREDICTIVE_ESTIMATE |
| online | 22197 | 62 | 11 % | pass | pass | 211.72 [104.45, 318.98] | 205.22 | 93.92 | PREDICTIVE_ESTIMATE |
| online | 85099C | 62 | 10 % | pass | pass | 86.57 [68.41, 104.74] | 86.21 | 17.23 | PREDICTIVE_ESTIMATE |
| online | 23284 | 56 | 12 % | pass | pass | 54.77 [31.22, 78.33] | 49.73 | 8.13 | PREDICTIVE_ESTIMATE |
| online | 23084 | 55 | 12 % | pass | pass | 267.43 [148.54, 386.32] | 220.12 | 52.92 | PREDICTIVE_ESTIMATE |

*Findings:*

* M5 Walmart CA_1 FOODS_3 (weekly shelf prices): a price cut raised own sales in 1/1 products; 0/1 passed every automatic check (placebo, overlap, group sizes) and would carry the CAUSAL label once an analyst confirms the adjustment set.
* Online Retail II (per-order wholesale prices): a price cut raised own sales in 10/10 products; 10/10 passed every automatic check (placebo, overlap, group sizes) and would carry the CAUSAL label once an analyst confirms the adjustment set.
* 10 estimates are more than double the product's normal daily sales. On Online Retail II this is what wholesale price tiers produce (large orders get lower prices), not a promotion effect: the automatic checks pass, yet the estimates are almost certainly biased. Check-based labelling cannot detect this kind of reverse causation; only the analyst's confirmation step can.
* Without ground truth these results show whether the estimates are plausible and stable, not whether they are right; E3 measures accuracy on synthetic data with known effects.

*Limitations:*

* Online Retail II prices vary with order size (wholesale price tiers), so 'price-cut days' partly reflect large orders: reverse causation that weekday and trend cannot remove. Its estimates are expected to be biased upward.
* M5 prices are weekly shelf prices of one store; promotions may coincide with unrecorded displays or flyers.
* Substitute and complement links on Online Retail II are derived from product names and co-purchase (docs/DATASETS.md); M5 has none.

## E10 — Real data at size: Olist order-to-cash, three months

*Question:* Does the whole C1 pipeline run on a full real dataset, at what cost, and does it find the orders known to be billed but never shipped?

*Data label:* `REAL_DATA`

*Runtime:* 176.4 s. *Parameters:* `{"dataset": "olist", "window": ["2018-01-01", "2018-04-01"], "folder": "data/converted/olist_3m"}`

**Scale and cost (temporary SQLite database, this machine)**

| Measure | Value |
|---|---|
| Rows uploaded | 241,053 |
| Files | 7 |
| Rows rejected | 0 |
| Upload, validate and commit (min) | 1.4 |
| Ledger, reconciliation and process mining (min) | 1.5 |
| Journal entries | 85,253 |
| Ledger balanced | yes |
| Peak process memory after load (MB) | 1,338 |
| Peak process memory after reconciliation (MB) | 2,617 |

**Known defect: orders billed but never handed to a carrier**

| Measure | Value |
|---|---|
| Expected from the converted files | 88 |
| Reported by C1 as billing_variance | 88 |
| Found and expected | 88 |
| Reported but not expected | 0 |
| Expected but missed | 0 |
| Recall | 100.0 % [95.8 %, 100.0 %] |
| Precision | 100.0 % [95.8 %, 100.0 %] |

**All reconciliation exceptions in the window**

| Check | Code | Severity | Count |
|---|---|---|---|
| payments | overpayment | error | 95 |
| order_to_cash | billing_variance | error | 88 |
| payments | overdue_receivable | warning | 34 |
| inventory_rollforward | insufficient_snapshots | warning | 1 |
| cash_rollforward | insufficient_snapshots | warning | 1 |
| order_to_cash | open_sales_orders | info | 1 |

*Findings:*

* Three months of Olist (241,053 rows) loaded with 0 rejected rows in 1.4 min, and reconciliation with process mining took 1.5 min on a temporary SQLite database; peak process memory was 2,617 MB.
* C1 reported 88 orders as billed but not shipped; 88 of the 88 known cases were found, 0 missed and 0 reported without being expected.
* Peak memory (2,617 MB) is above the 512 MB of Render's free instance: a dataset of this size needs a larger instance or a smaller upload window.

*Limitations:*

* A three-month window, not the full 1.1 million rows; time and memory for the full set were not measured.
* Timings are from one run on a Windows laptop with SQLite; PostgreSQL and other hardware will differ.
* Peak memory is that of the whole experiment process, including the test web app and libraries.

## Statistical reporting

* Intervals are t-based 95 % confidence intervals of the mean over worlds or cases (the unit of analysis), and Wilson intervals for proportions.
* Policies are compared on the same worlds and the same random demand and disruption draws (common random numbers); paired differences use the Wilcoxon signed-rank test.
* Unfavourable results are reported as they come out; findings are generated from the numbers, not written by hand.
* Real-data experiments (Part B) have one realised history: their intervals describe variation across products, origins or cases, not across repeated draws of the world.

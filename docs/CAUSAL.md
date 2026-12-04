# C3 — Causal spillover intervention

NexusIQ evaluates one bounded intervention: a **promotional price cut** on one product, with its effect on that
product (the *target*), on a declared **substitute** (expected to lose sales) and on a declared **complement**
(expected to gain). The engine is versioned `c3-causal-1`; the synthetic generator `c3-scm-1`.

Code: `backend/app/services/causal/` (`scm.py`, `estimators.py`, `panel.py`, `spillover.py`, `engine.py`).
Screen: **Intervention Workbench** (`/app/interventions`).

## Two modes

| Mode | Data | What it shows |
|---|---|---|
| **Ground-truth benchmark** | A simulated store-week panel whose true effects are known | Which estimators recover the truth; how biased the naive comparison is |
| **Your data** | The organization's committed sales orders, as a daily panel | Estimated effects, checks, label and a margin/stock scenario |

### Benchmark: structural causal model

Units are store-weeks (default 40 stores × 52 weeks, seed 7). Three confounders drive both promotion and demand:

* `traffic`: store size, fixed per store;
* `season`: a yearly cycle;
* `lag_target`: last week's demand shock for the target product.

Promotion assignment is logistic in these three, scaled by `confounding` (0 gives random assignment). Busy stores, peak
season and weak previous weeks attract promotions, so a naive promoted-vs-not comparison is biased by design.

True effects are multiplicative on expected units: target **+45 %**, substitute **−25 %**, complement **+30 %**. Both
potential outcomes are drawn with shared noise, so the true average treatment effect (ATE) in units is known exactly.

### Your data: daily panel

* One row per calendar day between the first target sale and the last sales order.
* **Treatment:** the target's quantity-weighted effective price that day (unit price × (1 − discount)) is at least
  `threshold` (default 5 %) below its median effective price. Days without a target sale carry the previous status
  forward.
* **Outcomes:** units per day of the target, substitute and complement.
* **Adjustment variables** (the user chooses): weekday dummies, a day-index trend, and a traffic proxy (orders per day
  that do not contain the target). The traffic proxy may itself respond to the promotion; using it is a stated
  assumption.

## Estimators

| Estimator | Method | Role |
|---|---|---|
| `naive` | Difference in means, Welch standard error | Comparison only; never used for impact |
| `backdoor` | DoWhy backdoor identification + linear regression; 95 % CI | Primary when fewer than 500 units |
| `dml` | EconML `LinearDML`. ≥ 500 units: gradient-boosted nuisance models, effect averaged over the confounders (`ate(X)`). < 500 units: ridge / logistic nuisance models, constant effect | Primary when 500 units or more |

The estimator used for impact is fixed **before** looking at results: DML with ≥ 500 units, otherwise backdoor.

**Refutations** (on the backdoor estimate): placebo treatment (permuted), random common cause, data subset (80 %).
**Overlap:** a logistic propensity model; the share of units with a propensity between 0.05 and 0.95.

## Labels

| Label | When |
|---|---|
| `CAUSAL_ESTIMATE` | All hold: the user confirmed the identification assumption; ≥ 5 promoted and ≥ 5 other days; placebo refutation passed; overlap ≥ 90 %; at least one adjustment variable |
| `PREDICTIVE_ESTIMATE` | Effects estimated, but any condition above fails (the reasons are listed) |
| `INSUFFICIENT_DATA` | Fewer than 3 promoted or 3 other days; nothing is estimated |

The identification assumption — no unmeasured common cause of promotion timing and demand beyond the adjustment set —
cannot be tested from data. Without the user's confirmation the result is never labelled causal. Benchmark runs are
labelled causal because the structure is known by construction.

## Impact scenario

For a planned promotion of `promotion_days` at the observed discount depth:

* units change = effect per day × days, per product;
* margin change: the target sells its baseline units at a lower margin plus the extra units at the promotional margin;
  substitute and complement units change at their normal margin (unit cost from the product master);
* uncertainty: Monte Carlo, 5,000 draws from each effect's 95 % interval (normal approximation, independent across
  products) → net margin p05 / p50 / p95 and the probability that margin rises;
* stock check: units needed vs. latest on-hand quantity per product.

The scenario carries the run's label: it is a causal scenario only if the run is `CAUSAL_ESTIMATE`.

## Persistence

Each run is stored as an `interventions` row with its parameters, data fingerprint, label, full result JSON and a
SHA-256 `content_hash` of the canonical result. Estimates are also stored one row per (role, estimator) in
`intervention_estimates`, with refutations and, for benchmarks, the true ATE. `model_runs` records the engine version,
software versions and run time. A run is marked **stale** when the organization's data fingerprint has changed since.
Audit actions: `intervention.estimated`, `intervention.benchmarked`.

## API

| Method | Route | Permission |
|---|---|---|
| GET | `/api/v1/interventions/candidates?threshold=` | `decision:read` |
| POST | `/api/v1/interventions/estimate` → 202 job | `decision:create` |
| POST | `/api/v1/interventions/benchmark` → 202 job | `decision:create` |
| GET | `/api/v1/interventions`, `/api/v1/interventions/{id}` | `decision:read` |

## Results (2026-12-04, local run)

### Benchmark, 40 stores × 52 weeks, seed 7, confounding 1.0 (synthetic, ground truth known)

| Product | True ATE (units) | Naive | Backdoor | DML |
|---|---|---|---|---|
| Target | +25.17 (+45.1 %) | 36.98 (46.9 % off) | 27.14 (7.8 % off) | 24.04 (4.5 % off) |
| Substitute | −10.37 (−25.0 %) | −1.27 (87.8 % off) | −10.90 (5.1 % off) | −10.11 (2.5 % off) |
| Complement | +9.67 (+30.0 %) | 20.14 (108.2 % off) | 11.35 (17.4 % off) | 9.27 (4.2 % off) |

Mean absolute error: naive 80.9 %, DML 3.7 %. The DML 95 % interval covers the truth for the substitute and complement
but narrowly misses it for the target; the backdoor interval covers it only for the substitute. Placebo refutation:
the effect falls from 27.14 to −0.06.

### ABC Retail demo, SKU-A promoted, SKU-B substitute, SKU-C complement (synthetic data, predictive label)

30 promoted and 59 other days, 10 % discount, adjustment for weekday and trend, assumptions not confirmed →
`PREDICTIVE_ESTIMATE`.

| Product | Backdoor effect per day | 95 % CI | Baseline per day |
|---|---|---|---|
| SKU-A | +5.57 (+100 %) | [2.83, 8.31] | 5.54 |
| SKU-B | −1.53 (−35 %) | [−3.43, 0.37] | 4.42 |
| SKU-C | +1.12 (+41 %) | [−0.42, 2.66] | 2.73 |

All three refutations passed; overlap 100 %. A 14-day promotion: net margin change p50 ₹2,781 (p05 −₹1,955, p95
₹7,543), 83 % chance of a rise; stock covers all three products.

The demo generator applies the +45 / −25 / +30 % multipliers to order-line quantities in promotion weeks and also adds
SKU-A to about half of the promotion-week orders that lack it. The true effect on daily SKU-A units is therefore larger
than +45 % and not known exactly; the screen shows the design parameters only as a reference, with this caveat.

## Limitations

* **Backdoor bias.** The backdoor estimator is a linear, constant-effect regression while the true effects are
  multiplicative; at seed 7 it is 17 % off on the complement. Tests allow it 25 %, DML 10 %.
* **Small samples.** An organization's daily panel is small (89 days in the demo). Below 500 units DML falls back to
  linear nuisance models with a constant effect; intervals are wide and the backdoor estimate is used for impact.
* **Effects are averaged** over the observed promoted days; they may differ for other discount depths or seasons.
* **No interference** between days is assumed (no pull-forward or post-promotion dip).
* Substitutes and complements are the ones declared in the product master; the engine does not discover them.
* The impact Monte Carlo treats the three effects as independent.
* Org-data promotions are inferred from prices; explicit promotion calendars are not ingested yet.

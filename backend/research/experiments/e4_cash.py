"""E4 Cash-constrained replenishment.

Controlled variation: opening cash, open supplier payables (from the reconciled ledger), customer collection lag and
supplier payment terms. Question: do NexusIQ plans keep the minimum cash reserve while meeting service, compared
with baselines B0-B4? Also the ablation "no financial reconciliation graph" (= B3: the optimiser sees the cash
balance but not the ledger's scheduled payables and receivables).
"""

from __future__ import annotations

import itertools

import numpy as np

from research.common import Experiment, ci, fmt, paired, rate, summary
from research.planning import CASH_PENALTY, POLICIES, POLICY_NAMES, make_world, policy_orders, score

GRID = {
    "cash_level": [0.4, 0.8, 1.4],
    "payables": [0.0, 0.6],
    "timing": [("favourable", 7, 1.5), ("unfavourable", 21, 0.5)],  # (name, collection lag, terms scale)
}


def run(scale: str = "full", out_dir=None) -> dict:
    seeds = [11, 12, 13] if scale == "full" else [11]
    runs = 8 if scale == "full" else 2
    grid = GRID if scale == "full" else {"cash_level": [0.4, 1.4], "payables": [0.6], "timing": GRID["timing"][:1]}
    ex = Experiment("E4", "Cash-constrained replenishment",
                    "Do plans keep the minimum cash reserve while meeting service goals?",
                    {"grid": {k: [list(v) if isinstance(v, tuple) else v for v in vs] for k, vs in grid.items()},
                     "seeds": seeds, "runs_per_world": runs, "items": 4, "horizon_days": 28,
                     "scenario": "base (Poisson demand noise only)", "policies": POLICY_NAMES})
    worlds = []
    for cash, pay, (tname, lag, tscale), seed in itertools.product(grid["cash_level"], grid["payables"],
                                                                   grid["timing"], seeds):
        p = make_world(seed, cash_level=cash, payables=pay, collect_lag=lag, terms_scale=tscale)
        row = {"cash_level": cash, "payables": pay, "timing": tname, "seed": seed, "policies": {}}
        for k in POLICIES:
            orders, how = policy_orders(k, p)
            row["policies"][k] = {**score(p, orders, seed=seed, runs=runs), **how, "orders": len(orders)}
        best = max(v["utility"] for v in row["policies"].values())
        for v in row["policies"].values():
            v["regret"] = best - v["utility"]
        row["nexusiq_feasible"] = row["policies"]["NexusIQ"].get("status") == "FEASIBLE"
        worlds.append(row)
    ex.raw["worlds"] = worlds

    def _shortfall(v):  # mean over runs of the largest shortfall below the reserve (utility = profit - 5 x it)
        return (v["profit"] - v["utility"]) / CASH_PENALTY

    def col(k, f):
        return [f(w["policies"][k]) for w in worlds]

    rows = []
    for k in POLICIES:
        rows.append([POLICY_NAMES[k], ci(summary(col(k, lambda v: v["utility"])), 0),
                     ci(summary(col(k, lambda v: v["regret"])), 0),
                     ci(rate(col(k, lambda v: v["any_breach"])), 0, pct=True),
                     ci(summary(col(k, lambda v: v["breach_share"]), (0, 1)), 0, pct=True),
                     ci(summary(col(k, _shortfall)), 0),
                     ci(summary(col(k, lambda v: v["fill_rate"]), (0, 1)), 1, pct=True),
                     fmt(float(np.mean(col(k, lambda v: v["profit"]))), 0)])
    ex.table(f"All {len(worlds)} worlds: mean over worlds (95 % CI)",
             ["Policy", "Utility", "Regret vs best policy", "Worlds with any breach", "Share of runs breaching",
              "Mean largest shortfall below reserve", "Fill rate", "Mean profit"], rows,
             "Utility = simulated profit − 5 × the largest shortfall below the cash reserve. Regret is measured "
             "against the best of these six policies in each world, not against a proven optimum.")

    feas = [w for w in worlds if w["nexusiq_feasible"]]
    infeas = [w for w in worlds if not w["nexusiq_feasible"]]
    rows = []
    for k in POLICIES:
        rows.append([POLICY_NAMES[k],
                     ci(rate([w["policies"][k]["any_breach"] for w in feas]), 0, pct=True),
                     ci(summary([w["policies"][k]["fill_rate"] for w in feas], (0, 1)), 1, pct=True),
                     ci(rate([w["policies"][k]["any_breach"] for w in infeas]), 0, pct=True)])
    ex.table("Split by whether NexusIQ found a feasible plan",
             ["Policy", f"Breach rate, feasible worlds (n={len(feas)})", "Fill rate, feasible worlds",
              f"Breach rate, worlds NexusIQ declared infeasible (n={len(infeas)})"], rows,
             "A breach in a feasible world can still come from demand noise: the plan is optimised on the forecast.")

    rows = []
    for k in [k for k in POLICIES if k != "NexusIQ"]:
        d = paired(col("NexusIQ", lambda v: v["utility"]), col(k, lambda v: v["utility"]))
        rows.append([f"NexusIQ − {k}", ci(d, 0), f"{d['wins']}/{d['losses']}/{d['ties']}",
                     fmt(d["wilcoxon_p"], 4) if d["wilcoxon_p"] is not None else "—"])
    ex.table("Paired utility difference over the same worlds", ["Comparison", "Mean difference (95 % CI)",
                                                                  "Wins/losses/ties", "Wilcoxon p"], rows)

    rows = []
    for (cash, tname) in itertools.product(grid["cash_level"], [t[0] for t in grid["timing"]]):
        ws = [w for w in worlds if w["cash_level"] == cash and w["timing"] == tname]
        rows.append([f"cash ×{cash}, {tname} timing", len(ws)] + [
            fmt(float(np.mean([w["policies"][k]["any_breach"] for w in ws])), 0, pct=True)
            for k in ("B2", "B3", "B4", "NexusIQ")] + [sum(not w["nexusiq_feasible"] for w in ws)])
    ex.table("Breach rate by cash level and timing", ["Condition", "Worlds", "B2", "B3", "B4", "NexusIQ",
                                                      "NexusIQ infeasible"], rows)

    n_b = rate(col("NexusIQ", lambda v: v["any_breach"]))
    b3 = rate(col("B3", lambda v: v["any_breach"]))
    inherent = [w for w in infeas if all(w["policies"][k]["any_breach"] for k in POLICIES)]
    ex.findings += [
        f"NexusIQ breached the reserve in {n_b['k']}/{n_b['n']} worlds; B3 (optimiser without ledger payables and "
        f"receivables) in {b3['k']}/{b3['n']}.",
        f"NexusIQ declared {len(infeas)} world(s) infeasible; in {len(inherent)} of them every policy, including "
        "placing no orders, breached the reserve, so the infeasibility was inherent.",
        f"Breach severity: mean largest shortfall {fmt(float(np.mean(col('NexusIQ', _shortfall))), 0)} for NexusIQ "
        f"vs {fmt(float(np.mean(col('B3', _shortfall))), 0)} for B3 and "
        f"{fmt(float(np.mean(col('B2', _shortfall))), 0)} for B2.",
        f"In worlds NexusIQ found feasible it still breached in "
        f"{sum(w['policies']['NexusIQ']['any_breach'] for w in feas)}/{len(feas)}: the plan is optimised on the "
        "forecast and runs cash close to the reserve, so demand noise can push it below. This is a negative result "
        "for the deterministic plan; the cash-conservative alternative or a buffer trades margin for safety.",
        "Ablation 'no financial reconciliation graph' is B3: same optimiser, without the ledger's scheduled cash "
        "flows.",
    ]
    ex.limitations += [
        "Worlds are synthetic (4 products, 28 days, Poisson demand at the forecast rate); the forecast is unbiased "
        "by construction, which favours every forecast-driven policy equally.",
        "B0 is scored as 'no new orders' because descriptive BI produces no order recommendation.",
        "Regret is relative to the best of the compared policies, not to the true optimum under uncertainty.",
    ]
    return ex.finish(out_dir)

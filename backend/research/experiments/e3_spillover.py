"""E3 Cross-product intervention.

Controlled variation: a price promotion on a target product with a substitute (cannibalised) and a complement,
across a grid of true effects, on the synthetic store-week structural causal model (confounded promotion
assignment). Question: does portfolio evaluation (target + spillovers, C3) capture the net category impact better
than a single-item scenario? This is also the ablation "no causal spillover estimation".

Policies decide whether to run the promotion (yes if the estimated median net margin change is positive):
* Single-item, naive    - unadjusted difference in means on the target only (predictive analytics, B1-like)
* Single-item, causal   - double ML on the target only (ablation: no spillover model)
* Portfolio, naive      - unadjusted estimates for all three products
* NexusIQ portfolio     - double ML for target, substitute and complement (C3)
Truth: the same margin calculation with the true average effects.
"""

from __future__ import annotations

import itertools

import numpy as np

from app.services.causal import estimators as est
from app.services.causal import scm, spillover
from research.common import Experiment, ci, rate, summary

PRODUCTS = {"T": {"unit_price": 100.0, "unit_cost": 60.0}, "S": {"unit_price": 100.0, "unit_cost": 55.0},
            "C": {"unit_price": 60.0, "unit_cost": 30.0}}
ROLES = {"target": "T", "substitute": "S", "complement": "C"}
DISCOUNT = 0.10
POLICIES = {"single_naive": "Single-item, naive", "single_dml": "Single-item, double ML (no spillovers)",
            "portfolio_naive": "Portfolio, naive", "nexusiq": "NexusIQ portfolio (double ML, C3)"}


def _net(effects: dict, baselines: dict) -> float:
    r = spillover.impact(effects, baselines, PRODUCTS, ROLES, DISCOUNT, 1, {}, seed=0)
    return r["net_margin_change"]["p50"]


def run(scale: str = "full", out_dir=None) -> dict:
    grid = {"target": [0.15, 0.45], "substitute": [-0.4, -0.15, 0.0], "complement": [0.0, 0.3]}
    seeds = [31, 32, 33] if scale == "full" else [31]
    if scale != "full":
        grid = {"target": [0.45], "substitute": [-0.4], "complement": [0.3]}
    stores, weeks = (40, 52) if scale == "full" else (20, 30)
    ex = Experiment("E3", "Cross-product intervention (spillovers)",
                    "Does portfolio evaluation capture the net category impact better than a single-item scenario?",
                    {"effect_grid": grid, "seeds": seeds, "stores": stores, "weeks": weeks, "confounding": 1.0,
                     "discount": DISCOUNT, "products": PRODUCTS, "decision_rule": "promote if median net margin "
                     "change > 0", "unit": "margin change per store-week"})
    cases = []
    for (te, se, ce), seed in itertools.product(itertools.product(*grid.values()), seeds):
        panel = scm.simulate(stores=stores, weeks=weeks, seed=seed,
                             effects={"target": te, "substitute": se, "complement": ce}, confounding=1.0)
        base = {r: float(panel.data[f"{r}_y0"].mean()) for r in ROLES}
        truth = {r: {"ate": panel.truth[r]["ate_units"], "ci_low": None, "ci_high": None} for r in ROLES}
        true_net = _net(truth, base)
        est_by = {}
        for role in ROLES:
            for e in est.run(panel.data, "promo", role, scm.CONFOUNDERS, which=("naive", "dml"), refute=False,
                             seed=seed):
                est_by[(role, e.estimator)] = e.as_dict()
        nets = {
            "single_naive": _net({"target": est_by[("target", "naive")]}, base),
            "single_dml": _net({"target": est_by[("target", "dml")]}, base),
            "portfolio_naive": _net({r: est_by[(r, "naive")] for r in ROLES}, base),
            "nexusiq": _net({r: est_by[(r, "dml")] for r in ROLES}, base),
        }
        row = {"effects": {"target": te, "substitute": se, "complement": ce}, "seed": seed, "true_net": true_net,
               "true_ate": {r: truth[r]["ate"] for r in ROLES}, "policies": {}}
        for k, v in nets.items():
            promote = v > 0
            right = promote == (true_net > 0)
            row["policies"][k] = {"net": v, "abs_error": abs(v - true_net), "promote": promote, "correct": right,
                                  "regret": 0.0 if right else abs(true_net)}
        for role in ("substitute", "complement"):
            t = truth[role]["ate"]
            for name in ("naive", "dml"):
                a = est_by[(role, name)]["ate"]
                row[f"{role}_{name}_sign_ok"] = None if abs(t) < 1e-9 else bool(np.sign(a) == np.sign(t))
                row[f"{role}_{name}_covers"] = None if est_by[(role, name)]["ci_low"] is None else bool(
                    est_by[(role, name)]["ci_low"] <= t <= est_by[(role, name)]["ci_high"])
        cases.append(row)
    ex.raw["cases"] = cases

    rows = []
    for k, name in POLICIES.items():
        ps = [c["policies"][k] for c in cases]
        rows.append([name, ci(summary([p["abs_error"] for p in ps]), 1), ci(rate([p["correct"] for p in ps]), 0,
                                                                              pct=True),
                     ci(summary([p["regret"] for p in ps]), 1)])
    ex.table(f"Net category margin change: error and decision quality over {len(cases)} cases",
             ["Policy", "Abs. error of net margin change", "Correct promote / don't promote", "Decision regret"],
             rows, "Margin change per store-week, in currency units. Regret is the true net change forgone or "
                   "incurred by a wrong decision (0 when correct).")

    rows = []
    for role in ("substitute", "complement"):
        for name in ("naive", "dml"):
            rows.append([role, name, ci(rate([c[f"{role}_{name}_sign_ok"] for c in cases]), 0, pct=True),
                         ci(rate([c[f"{role}_{name}_covers"] for c in cases]), 0, pct=True)])
    ex.table("Spillover estimates (cases with a non-zero true spillover for the sign)",
             ["Product", "Estimator", "Sign correct", "95 % CI covers the truth"], rows)

    rows = []
    for c in cases:
        e = c["effects"]
        rows.append([f"{e['target']:+.0%} / {e['substitute']:+.0%} / {e['complement']:+.0%}", c["seed"],
                     f"{c['true_net']:,.1f}"] + [f"{c['policies'][k]['net']:,.1f}"
                                                  + ("" if c["policies"][k]["correct"] else " ✗") for k in POLICIES])
    ex.table("Per case: true and estimated net margin change (✗ = wrong decision)",
             ["Effects target / substitute / complement", "Seed", "True"] + list(POLICIES.values()), rows)

    acc = {k: rate([c["policies"][k]["correct"] for c in cases]) for k in POLICIES}
    ex.findings += [
        "Correct promotion decisions: " + "; ".join(f"{POLICIES[k]} {a['k']}/{a['n']}" for k, a in acc.items())
        + ".",
        "Ablation 'no causal spillover estimation' is the single-item double-ML policy: it ignores the substitute's "
        "lost margin and the complement's gain.",
    ]
    ex.limitations += [
        "The structural causal model is synthetic with all confounders observed; the double-ML advantage over naive "
        "estimates depends on that.",
        "Effects are treated as independent in the margin Monte Carlo (as in the product).",
        "One target, one substitute and one complement; no cross-store interference.",
    ]
    return ex.finish(out_dir)

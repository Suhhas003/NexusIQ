"""E5 Execution disruption.

Controlled variation: supplier delays, partial deliveries, a rejected order, late customer payments, demand shocks
and a random mix. Question: does replanning during execution improve feasibility and utility? This is also the
ablation "no execution-noise modelling / replanning": the same NexusIQ plan played as planned vs with replanning,
on identical demand and disruption draws (common random numbers).
"""

from __future__ import annotations

import itertools

import numpy as np

from research.common import Experiment, ci, paired, rate, summary
from research.planning import make_world, policy_orders, score

SCENARIOS = ["base", "supplier_delay", "partial_delivery", "order_rejected", "late_collection", "demand_surge",
             "combined", "random_mix"]


def run(scale: str = "full", out_dir=None) -> dict:
    seeds = [21, 22, 23, 24, 25, 26] if scale == "full" else [21]
    runs = 5 if scale == "full" else 1
    scenarios = SCENARIOS if scale == "full" else ["base", "supplier_delay"]
    ex = Experiment("E5", "Execution disruption and replanning",
                    "Does replanning improve plan feasibility and utility when execution deviates?",
                    {"seeds": seeds, "runs_per_scenario": runs, "scenarios": scenarios, "cash_level": 1.0,
                     "payables": 0.4, "items": 4, "horizon_days": 28,
                     "replanning": "up to 3 replans per run, CP-SAT work limit 3 per replan (C4 simulator)"})
    cells = []
    for seed in seeds:
        p = make_world(seed, cash_level=1.0, payables=0.4)
        orders, how = policy_orders("NexusIQ", p)
        rule, _ = policy_orders("B2", p)
        for sc in scenarios:
            a = score(p, orders, seed=seed, runs=runs, scenario=sc, replan=False)
            b = score(p, orders, seed=seed, runs=runs, scenario=sc, replan=True)
            c = score(p, rule, seed=seed, runs=runs, scenario=sc, replan=False)
            cells.append({"seed": seed, "scenario": sc, "plan": how, "as_planned": a, "replanned": b, "rule_B2": c})
    ex.raw["cells"] = cells

    rows = []
    for sc in scenarios:
        cs = [c for c in cells if c["scenario"] == sc]
        du = paired([c["replanned"]["utility"] for c in cs], [c["as_planned"]["utility"] for c in cs])
        rows.append([sc, len(cs),
                     ci(summary([c["as_planned"]["fill_rate"] for c in cs], (0, 1)), 1, pct=True),
                     ci(summary([c["replanned"]["fill_rate"] for c in cs], (0, 1)), 1, pct=True),
                     f"{np.mean([c['as_planned']['breach_share'] for c in cs]) * 100:.0f} % → "
                     f"{np.mean([c['replanned']['breach_share'] for c in cs]) * 100:.0f} %",
                     ci(du, 0), f"{np.mean([c['replanned']['replans'] for c in cs]):.1f}"])
    ex.table("NexusIQ plan: as planned vs with replanning (paired, same draws)",
             ["Scenario", "Worlds", "Fill as planned", "Fill replanned", "Runs breaching reserve",
              "Utility gain from replanning (95 % CI)", "Replans per run"], rows,
             "Utility = simulated profit − 5 × the largest shortfall below the cash reserve.")

    rows = []
    for sc in scenarios:
        cs = [c for c in cells if c["scenario"] == sc]
        d = paired([c["replanned"]["utility"] for c in cs], [c["rule_B2"]["utility"] for c in cs])
        rows.append([sc, ci(summary([c["rule_B2"]["fill_rate"] for c in cs], (0, 1)), 1, pct=True),
                     f"{np.mean([c['rule_B2']['breach_share'] for c in cs]) * 100:.0f} %", ci(d, 0),
                     f"{d['wins']}/{d['losses']}/{d['ties']}"])
    ex.table("NexusIQ with replanning vs B2 reorder-point rule", ["Scenario", "B2 fill", "B2 runs breaching",
                                                                    "NexusIQ − B2 utility (95 % CI)",
                                                                    "Wins/losses/ties"], rows)

    all_d = paired([c["replanned"]["utility"] for c in cells], [c["as_planned"]["utility"] for c in cells])
    feas_a = rate([c["as_planned"]["breach_share"] == 0 for c in cells])
    feas_b = rate([c["replanned"]["breach_share"] == 0 for c in cells])
    worse = [c for c in cells if c["replanned"]["utility"] < c["as_planned"]["utility"] - 1]
    ex.findings += [
        f"Across all {len(cells)} world-scenario cells, replanning changed utility by {ci(all_d, 0)} "
        f"(wins/losses/ties {all_d['wins']}/{all_d['losses']}/{all_d['ties']}).",
        f"Cells with no reserve breach in any run: {feas_a['k']}/{feas_a['n']} as planned, "
        f"{feas_b['k']}/{feas_b['n']} with replanning.",
        f"Replanning lowered utility in {len(worse)} cell(s): "
        + (", ".join(sorted({c['scenario'] for c in worse})) if worse else "none") + ".",
    ]
    ex.limitations += [
        "Replanning sees the realised state with no information delay and replans at most three times.",
        "Disruption magnitudes are fixed scenario parameters, not estimated from data.",
        "Few runs per cell; the unit of analysis for confidence intervals is the world, not the run.",
    ]
    return ex.finish(out_dir)

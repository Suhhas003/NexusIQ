"""Run the M8 evaluation and write docs/results/*.json and docs/EXPERIMENTS.md.

    cd backend
    python -m research.run_all                  # full suite (tens of minutes)
    python -m research.run_all --only E1,E4     # a subset
    python -m research.run_all --scale smoke    # tiny sizes, for a quick check

E1-E6 are SIMULATED on SYNTHETIC data with known ground truth. E7-E10 use the real public datasets in the git-ignored
data/converted/ (they report themselves as skipped when the data is absent); see docs/EXPERIMENTS.md for labels.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
import warnings

from research.common import RESULTS_DIR, ROOT
from research.experiments import (e1_missingness, e2_reconciliation, e3_spillover, e4_cash, e5_disruption,
                                  e6_outcomes, e7_real_backtest, e8_real_p2p, e9_real_causal, e10_real_scale)
from research.planning import POLICY_NAMES

EXPERIMENTS = {"E1": e1_missingness, "E2": e2_reconciliation, "E3": e3_spillover, "E4": e4_cash,
               "E5": e5_disruption, "E6": e6_outcomes, "E7": e7_real_backtest, "E8": e8_real_p2p,
               "E9": e9_real_causal, "E10": e10_real_scale}
SYNTHETIC = ("E1", "E2", "E3", "E4", "E5", "E6")

ABLATIONS = [
    ("No financial reconciliation graph (C1)", "E2, E4",
     "E2: no validator, so injected defects go undetected and the altered stock count is used as true. "
     "E4: B3, the optimiser without the ledger's payables and receivables."),
    ("No decision-specific evidence acquisition (C2)", "E1", "Missing values filled with fixed defaults; no "
                                                              "requests, no VOI, no abstention."),
    ("No causal spillover estimation (C3)", "E3", "Single-item double ML: the target's effect only."),
    ("No execution-noise modelling / replanning (C4)", "E5", "The same plan played as planned on the same draws."),
    ("No decision provenance and outcome evaluation (C5)", "E6", "No hashes or trails: tampering cannot be "
                                                                  "detected; no matched-baseline evaluation."),
]


def render(results: list[dict], scale: str) -> str:
    out = ["# NexusIQ — Research evaluation", "",
           "The evaluation has two parts, and every experiment states its data label.", "",
           "* **Part A (E1–E6): SIMULATED on SYNTHETIC data.** Seeded simulations of synthetic worlds with known "
           "ground truth, so accuracy can be measured. None of it is a measured business result.",
           "* **Part B (E7–E10): REAL public data** (Online Retail II, M5, BPI Challenge 2019, Olist; see "
           "[DATASETS.md](DATASETS.md)). Demand, prices, orders and events are real; where a dataset lacks costs, "
           "suppliers, stock or cash, those are reconstructed under stated assumptions and say so. Real data has no "
           "answer key for most questions, so Part B tests behaviour on real patterns, and accuracy only where the "
           "data itself provides a reference (E8, E10).", "",
           f"Generated {results[0]['generated_at'] if results else ''} at scale `{scale}` by `python -m "
           "research.run_all`. Raw results (every case) are in [`docs/results/`](results/). Part A reproduces "
           "exactly on the same software versions; Part B needs the downloaded datasets.", "",
           "## Baselines", "", "| Key | Baseline | Information it uses |", "|---|---|---|",
           "| B0 | Traditional BI | KPIs and reports only; it makes no recommendation, so its outcome is the status quo |",
           "| B1 | Predictive analytics | Demand forecast → order-up-to quantity; no optimiser, no cash view (E4); "
           "naive correlational effects (E3) |",
           "| B2 | Rule-based | Reorder point (s, S) with fixed thresholds; ignores cash and capacity |",
           "| B3 | Predict-then-optimise | CP-SAT on the forecast with stock, supplier and cash-balance constraints, but "
           "not the ledger's scheduled payables and receivables |",
           "| B4 | Process-only policy | The same optimiser on process data with no financial constraints |",
           "| — | NexusIQ full | " + POLICY_NAMES["NexusIQ"] + ", plus C2 evidence, C3 spillovers, replanning and "
           "C5 verification where the experiment exercises them |", "",
           "## Ablations", "", "| Module removed | Experiment | How it is removed |", "|---|---|---|"]
    out += [f"| {a} | {e} | {how} |" for a, e, how in ABLATIONS]
    out += ["", "## Summary of findings", ""]
    for part, keys in (("Part A — synthetic, known ground truth", SYNTHETIC),
                       ("Part B — real public data", tuple(k for k in EXPERIMENTS if k not in SYNTHETIC))):
        rs = [r for r in results if r["key"] in keys]
        if not rs:
            continue
        out += [f"### {part}", ""]
        for r in rs:
            out.append(f"**{r['key']} {r['title']}.** " + " ".join(r["findings"]))
            out.append("")
    for r in results:
        out += ["", f"## {r['key']} — {r['title']}", "", f"*Question:* {r['question']}", "",
                f"*Data label:* `{r.get('label', '')}`" + (f". *Status:* {r['status']}" if r.get("status", "ran")
                                                            != "ran" else ""), "",
                f"*Runtime:* {r['seconds']} s. *Parameters:* `{json.dumps(_short(r['params']))}`", ""]
        for t in r["tables"]:
            out += [f"**{t['title']}**", "", "| " + " | ".join(t["columns"]) + " |",
                    "|" + "---|" * len(t["columns"])]
            out += ["| " + " | ".join(str(c).replace("|", "/") for c in row) + " |" for row in t["rows"]]
            if t.get("note"):
                out += ["", f"*{t['note']}*"]
            out.append("")
        out += ["*Findings:*", ""] + [f"* {f}" for f in r["findings"]]
        out += ["", "*Limitations:*", ""] + [f"* {x}" for x in r["limitations"]]
    out += ["", "## Statistical reporting", "",
            "* Intervals are t-based 95 % confidence intervals of the mean over worlds or cases (the unit of "
            "analysis), and Wilson intervals for proportions.",
            "* Policies are compared on the same worlds and the same random demand and disruption draws (common "
            "random numbers); paired differences use the Wilcoxon signed-rank test.",
            "* Unfavourable results are reported as they come out; findings are generated from the numbers, not "
            "written by hand.",
            "* Real-data experiments (Part B) have one realised history: their intervals describe variation across "
            "products, origins or cases, not across repeated draws of the world.", ""]
    return "\n".join(out)


def _short(d, depth=0):
    if isinstance(d, dict):
        return {k: _short(v, depth + 1) for k, v in d.items() if k not in ("products", "policies", "defects")}
    return d


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scale", choices=["full", "smoke"], default="full")
    ap.add_argument("--only", default="")
    a = ap.parse_args(argv)
    warnings.filterwarnings("ignore")
    logging.disable(logging.WARNING)
    keys = [k.strip().upper() for k in a.only.split(",") if k.strip()] or list(EXPERIMENTS)
    out_dir = RESULTS_DIR if a.scale == "full" else RESULTS_DIR / "smoke"
    for k in keys:
        t = time.perf_counter()
        print(f"{k} ...", flush=True)
        EXPERIMENTS[k].run(a.scale, out_dir)
        print(f"{k} done in {time.perf_counter() - t:.0f} s", flush=True)
    results = [json.loads((out_dir / f"{k}.json").read_text(encoding="utf-8")) for k in EXPERIMENTS
               if (out_dir / f"{k}.json").exists()]
    if a.scale == "full":
        (ROOT / "docs" / "EXPERIMENTS.md").write_text(render(results, a.scale), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

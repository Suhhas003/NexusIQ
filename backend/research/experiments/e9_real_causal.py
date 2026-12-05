"""E9 Price-cut effects on real sales (M5 and Online Retail II).

Question: on real price variation, do NexusIQ's C3 estimates behave like credible causal estimates? There is no
ground truth in real data, so this experiment checks *behaviour*, not accuracy:

* does the placebo refutation pass, is there overlap, are there enough price-cut days;
* does a price cut raise the product's own sales (the expected sign) and is the interval clear of zero;
* how far apart are the naive difference and the adjusted (double ML) estimate.

The products tested are the ones the app itself proposes (most price-cut days first). The analyst's confirmation of
the adjustment set is not given, because nobody can confirm it for these datasets, so no result can carry the
CAUSAL label; the label the app would give with confirmation is reported separately.
"""

from __future__ import annotations

import uuid

from app.models import Organization
from app.services.adapters.load import load_dir
from app.services.c1.state import load_state
from app.services.causal import engine as c3
from app.services.causal import panel
from research import real
from research.common import Experiment, ci, fmt, rate, summary
from research.system import temp_system

DATASETS = {"m5_completed": "M5 Walmart CA_1 FOODS_3 (weekly shelf prices)",
            "online_retail_ii_completed": "Online Retail II (per-order wholesale prices)"}


def run(scale: str = "full", out_dir=None) -> dict:
    per = 10 if scale == "full" else 2
    ex = Experiment("E9", "Price-cut effects on real sales",
                    "On real price variation, do C3 estimates pass their own checks and show the expected sign?",
                    {"products_per_dataset": per, "price_cut_threshold": 0.05, "adjustment": ["weekday", "trend"]})
    ex.label = real.LABEL_REAL_PANEL
    results = []
    for key, title in DATASETS.items():
        f = real.folder(key)
        if f is None or (scale != "full" and key != "m5_completed"):  # smoke: the small M5 set only
            continue
        with temp_system() as S:
            u = S.user()
            oid, _ = S.org(u, f"{key} causal")
            with S.factory() as db:
                org = db.get(Organization, uuid.UUID(oid))
                m = real.manifest(f)
                org.base_currency = m["organization_currency"]
                db.commit()
                load_dir(db, org, None, f)
                state = load_state(db, org)
                cands = panel.candidates(state, 0.05, limit=per)
                for c in cands:
                    r = c3.analyse_org(state, target=c["sku"], substitute=c.get("substitute_sku") or None,
                                       complement=c.get("complement_sku") or None, threshold=0.05,
                                       adjustment=["weekday", "trend"], assumptions_confirmed=False, days=7, seed=0)
                    tgt = {e["estimator"]: e for e in r.get("estimates", []) if e["role"] == "target"}
                    chk = {x["check"]: x["passed"] for x in r.get("checks", [])}
                    dml, nv = tgt.get("dml"), tgt.get("naive")
                    results.append({
                        "dataset": key, "sku": c["sku"], "label": r["label"], "price_cut_days": c["price_cut_days"],
                        "panel_days": r["panel"]["days"], "discount_depth": r["panel"]["discount_depth"],
                        "checks": chk, "causal_if_confirmed": all(v for k, v in chk.items()
                                                                  if k != "assumptions_confirmed") if chk else False,
                        "baseline": dml["baseline"] if dml else None,
                        "dml": {k: dml[k] for k in ("ate", "ci_low", "ci_high")} if dml else None,
                        "naive": nv["ate"] if nv else None,
                        "roles": r["roles"]})
    if not results:
        ex.status = "skipped: data/converted/*_completed not found"
        ex.findings.append("Not run on this machine: the public datasets are not present.")
        return ex.finish(out_dir)
    ex.raw["products"] = results

    rows = []
    for key, title in DATASETS.items():
        rs = [r for r in results if r["dataset"] == key]
        if not rs:
            continue
        est = [r for r in rs if r["dml"]]
        pos = rate([r["dml"]["ate"] > 0 for r in est])
        clear = rate([r["dml"]["ci_low"] > 0 or r["dml"]["ci_high"] < 0 for r in est])
        rel = summary([r["dml"]["ate"] / r["baseline"] for r in est if r["baseline"]])
        gap = summary([abs(r["naive"] - r["dml"]["ate"]) / r["baseline"] for r in est
                       if r["baseline"] and r["naive"] is not None])
        rows.append([title, len(rs), ci(rate([r["checks"].get("placebo_refutation") for r in rs]), 0, pct=True),
                     ci(rate([r["checks"].get("overlap") for r in rs]), 0, pct=True),
                     ci(rate([r["causal_if_confirmed"] for r in rs]), 0, pct=True),
                     ci(pos, 0, pct=True), ci(clear, 0, pct=True), ci(rel, 0, pct=True), ci(gap, 0, pct=True)])
    ex.table("C3 on real price cuts (target product, double ML)",
             ["Data", "Products", "Placebo test passed", "Overlap passed", "Would be CAUSAL if confirmed",
              "Price cut raises own sales", "95 % CI excludes 0", "Effect / baseline sales", "|naive - DML| / baseline"],
             rows, note="No ground truth: these are checks of behaviour. Products are the app's own candidates.")
    det = [[r["dataset"].split("_")[0], r["sku"], r["price_cut_days"], fmt(r["discount_depth"], 0, pct=True),
            "pass" if r["checks"].get("placebo_refutation") else "fail",
            "pass" if r["checks"].get("overlap") else "fail",
            f"{fmt(r['dml']['ate'], 2)} [{fmt(r['dml']['ci_low'], 2)}, {fmt(r['dml']['ci_high'], 2)}]"
            if r["dml"] else "—", fmt(r["naive"], 2), fmt(r["baseline"], 2), r["label"]] for r in results]
    ex.table("Per product", ["Data", "SKU", "Price-cut days", "Mean cut", "Placebo", "Overlap",
                             "DML effect, units/day [95 % CI]", "Naive", "Baseline units/day", "App label"], det)
    for key, title in DATASETS.items():
        rs = [r for r in results if r["dataset"] == key and r["dml"]]
        if not rs:
            continue
        pos = sum(r["dml"]["ate"] > 0 for r in rs)
        ok = sum(r["causal_if_confirmed"] for r in rs)
        ex.findings.append(f"{title}: a price cut raised own sales in {pos}/{len(rs)} products; {ok}/{len(rs)} "
                           "passed every automatic check (placebo, overlap, group sizes) and would carry the CAUSAL "
                           "label once an analyst confirms the adjustment set.")
    big = [r for r in results if r["dml"] and r["baseline"] and r["dml"]["ate"] / r["baseline"] > 1]
    if big:
        ex.findings.append(
            f"{len(big)} estimates are more than double the product's normal daily sales. On Online Retail II this is "
            "what wholesale price tiers produce (large orders get lower prices), not a promotion effect: the "
            "automatic checks pass, yet the estimates are almost certainly biased. Check-based labelling cannot "
            "detect this kind of reverse causation; only the analyst's confirmation step can.")
    ex.findings.append("Without ground truth these results show whether the estimates are plausible and stable, "
                       "not whether they are right; E3 measures accuracy on synthetic data with known effects.")
    ex.limitations += [
        "Online Retail II prices vary with order size (wholesale price tiers), so 'price-cut days' partly reflect "
        "large orders: reverse causation that weekday and trend cannot remove. Its estimates are expected to be "
        "biased upward.",
        "M5 prices are weekly shelf prices of one store; promotions may coincide with unrecorded displays or flyers.",
        "Substitute and complement links on Online Retail II are derived from product names and co-purchase "
        "(docs/DATASETS.md); M5 has none.",
    ]
    return ex.finish(out_dir)

"""C3 engine: estimate the own and spillover effects of a promotional price cut, label them honestly, and translate
them into margin and stock impact.

Labels (master instruction, assumption A4):
* CAUSAL_ESTIMATE      - synthetic benchmark (true model known), or organization data where the user has confirmed
                         the adjustment set blocks every common cause, both groups have at least 5 days, promoted
                         and other days overlap in the adjustment variables, and the placebo refutation passes.
* PREDICTIVE_ESTIMATE  - an adjusted association: the assumptions are not confirmed or a check failed. Usable for
                         scenarios, not as proof of cause.
* INSUFFICIENT_DATA    - fewer than 3 promoted or 3 non-promoted days; nothing is estimated.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from collections import defaultdict
from importlib.metadata import version

from app.services.causal import estimators as est
from app.services.causal import panel as pnl
from app.services.causal import scm, spillover

ENGINE_VERSION = "c3-causal-1"
MIN_GROUP_CAUSAL = 5
MIN_GROUP = 3
ROLES = ("target", "substitute", "complement")


def software() -> dict:
    out = {}
    for pkg in ("dowhy", "econml", "scikit-learn", "numpy", "pandas"):
        try:
            out[pkg] = version(pkg)
        except Exception:  # pragma: no cover
            out[pkg] = None
    return out


def clean(v):
    """JSON-safe copy: NaN/inf become None (PostgreSQL JSON rejects them), numpy scalars become Python numbers."""
    if isinstance(v, dict):
        return {k: clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [clean(x) for x in v]
    if hasattr(v, "item") and not isinstance(v, (str, bytes)):
        v = v.item()
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return v


def content_hash(content: dict) -> str:
    return hashlib.sha256(json.dumps(content, sort_keys=True, default=str).encode()).hexdigest()


def _finite(x) -> bool:
    return x is not None and isinstance(x, (int, float)) and math.isfinite(x)


def _chosen(rows: list[dict], n: int) -> dict | None:
    """Estimate used for impact, by a rule fixed in advance: DML when the sample has at least SMALL_SAMPLE units,
    otherwise the backdoor regression (lower variance); the other one as fallback; never the naive difference."""
    order = ("dml", "backdoor") if n >= est.SMALL_SAMPLE else ("backdoor", "dml")
    for name in order:
        r = next((r for r in rows if r["estimator"] == name), None)
        if r and _finite(r["ate"]) and _finite(r["ci_low"]) and _finite(r["ci_high"]):
            return r
    return None


def analyse_org(state, *, target: str, substitute: str | None, complement: str | None, threshold: float,
                adjustment: list[str], assumptions_confirmed: bool, days: int, seed: int = 0) -> dict:
    t0 = time.perf_counter()
    products = {p.sku: {"unit_price": float(p.unit_price), "unit_cost": float(p.unit_cost), "name": p.name}
                for p in state.products}
    p = pnl.build(state, target, substitute, complement, threshold, adjustment)
    df = p.data
    base = {"source": "org_data", "roles": p.roles, "is_synthetic": state.is_synthetic,
            "data_fingerprint": state.fingerprint, "engine_version": ENGINE_VERSION,
            "parameters": {"price_cut_threshold": threshold, "adjustment": adjustment,
                           "assumptions_confirmed": assumptions_confirmed, "promotion_days": days, "seed": seed},
            "adjustment_set": p.confounders, "dag": _dag(p.confounders, list(p.roles)),
            "assumptions": _assumptions(adjustment, threshold), "notes": list(p.notes)}
    n_t = int(df["promo"].sum()) if len(df) else 0
    n_c = int(len(df) - n_t)
    base["panel"] = {"days": len(df), "promoted_days": n_t, "other_days": n_c,
                     "first_day": str(p.first_day) if p.first_day else None,
                     "last_day": str(p.last_day) if p.last_day else None, "dropped_days": p.dropped_days,
                     "reference_price": p.reference_price, "promo_price": p.promo_price,
                     "discount_depth": p.discount_depth,
                     "series": [{"day": str(r.day), "promo": int(r.promo), **{k: float(getattr(r, k)) for k in p.roles}}
                                for r in df.itertuples(index=False)] if len(df) else []}
    if n_t < MIN_GROUP or n_c < MIN_GROUP:
        base.update(label="INSUFFICIENT_DATA", estimates=[], impact=None, checks=[],
                    reasons=[f"{n_t} promoted and {n_c} other days; at least {MIN_GROUP} of each are needed. Promoted "
                             f"days are days when {target} sold at least {threshold:.0%} below its median price."])
        base["seconds"] = round(time.perf_counter() - t0, 2)
        return base

    rows: list[dict] = []
    baselines = {}
    for role in p.roles:
        baselines[role] = float(df.loc[df["promo"] == 0, role].mean())
        for e in est.run(df, "promo", role, p.confounders, refute=(role == "target"), seed=seed):
            d = e.as_dict()
            rows.append({"role": role, "sku": p.roles[role], "baseline": baselines[role], "true_ate": None, **d})

    placebo = next((r for r in rows[0:3] for x in r.get("refutations", []) if x.get("test") == "placebo_treatment"),
                   None)
    placebo_ok = bool(placebo) and all(x.get("passed") for x in placebo["refutations"]
                                       if x.get("test") == "placebo_treatment")
    ov = est.overlap(df, "promo", p.confounders)
    ov_ok = ov["share_in_support"] is not None and ov["share_in_support"] >= 0.9
    checks = [
        {"check": "assumptions_confirmed", "passed": assumptions_confirmed,
         "detail": "The user confirmed that the adjustment set blocks every common cause of promotion timing and "
                   "demand." if assumptions_confirmed else "Not confirmed by the user."},
        {"check": "group_sizes", "passed": n_t >= MIN_GROUP_CAUSAL and n_c >= MIN_GROUP_CAUSAL,
         "detail": f"{n_t} promoted and {n_c} other days (at least {MIN_GROUP_CAUSAL} each for a causal label)."},
        {"check": "placebo_refutation", "passed": placebo_ok,
         "detail": "A permuted placebo promotion shows no effect on the target." if placebo_ok
         else "The placebo test did not pass or could not run."},
        {"check": "overlap", "passed": ov_ok,
         "detail": (f"{ov['share_in_support']:.0%} of days have an estimated promotion probability between 5 % and "
                    "95 % (at least 90 % needed)") if ov["share_in_support"] is not None
         else "Overlap could not be assessed."},
        {"check": "measured_confounders", "passed": bool(p.confounders),
         "detail": ", ".join(p.confounders) or "No adjustment variables selected."},
    ]
    label = "CAUSAL_ESTIMATE" if all(c["passed"] for c in checks) else "PREDICTIVE_ESTIMATE"
    reasons = [c["detail"] for c in checks if not c["passed"]]

    chosen = {}
    for role in p.roles:
        c = _chosen([r for r in rows if r["role"] == role], len(df))
        if c:
            chosen[role] = c
    on_hand = _on_hand(state)
    impact = None
    if "target" in chosen and target in products:
        impact = spillover.impact({r: {"ate": c["ate"], "ci_low": c["ci_low"], "ci_high": c["ci_high"]}
                                   for r, c in chosen.items()}, baselines, products, p.roles,
                                  p.discount_depth or threshold, days, {s: on_hand.get(s) for s in p.roles.values()},
                                  seed=seed)
        impact["estimator_used"] = {r: c["estimator"] for r, c in chosen.items()}
    base.update(label=label, estimates=rows, checks=checks, reasons=reasons, impact=impact,
                design_reference=_design_reference(state, p.roles))
    base["seconds"] = round(time.perf_counter() - t0, 2)
    return base


def benchmark(*, stores: int, weeks: int, seed: int, confounding: float) -> dict:
    t0 = time.perf_counter()
    panel = scm.simulate(stores=stores, weeks=weeks, seed=seed, confounding=confounding)
    rows = []
    for role in ROLES:
        truth = panel.truth[role]
        baseline = float(panel.data[f"{role}_y0"].mean())
        for e in est.run(panel.data, "promo", role, scm.CONFOUNDERS, refute=(role == "target"), seed=seed):
            d = e.as_dict()
            err = d["ate"] - truth["ate_units"] if _finite(d["ate"]) else None
            rows.append({"role": role, "sku": None, "baseline": baseline, "true_ate": truth["ate_units"], **d,
                         "error": err, "abs_pct_error": abs(err) / abs(truth["ate_units"]) * 100 if err is not None
                         else None,
                         "covers_truth": (d["ci_low"] <= truth["ate_units"] <= d["ci_high"])
                         if _finite(d["ci_low"]) and _finite(d["ci_high"]) else None})
    summary = defaultdict(dict)
    for r in rows:
        summary[r["estimator"]][r["role"]] = r["abs_pct_error"]
    content = {"source": "synthetic_benchmark", "label": "CAUSAL_ESTIMATE", "is_synthetic": True,
               "engine_version": ENGINE_VERSION, "scm": panel.params, "truth": panel.truth,
               "dag": [list(e) for e in scm.DAG_EDGES], "adjustment_set": scm.CONFOUNDERS, "estimates": rows,
               "mean_abs_pct_error": {k: sum(v.values()) / len(v) for k, v in summary.items()
                                      if all(x is not None for x in v.values())},
               "assumptions": [
                   "Units are store-weeks; promotion assignment depends on store traffic, season and the previous "
                   "week's demand shock, which also drive demand (confounding by design).",
                   "All confounders are observed and given to the backdoor and DML estimators; the naive estimator "
                   "ignores them.",
                   "True effects are computed from both potential outcomes of every unit, drawn with shared noise.",
               ]}
    content["seconds"] = round(time.perf_counter() - t0, 2)
    return content


def _on_hand(state) -> dict[str, float]:
    latest: dict[str, tuple] = {}
    for s in state.inventory:
        cur = latest.get(s.sku)
        if cur is None or s.as_of > cur[0]:
            latest[s.sku] = (s.as_of, float(s.on_hand_qty))
        elif s.as_of == cur[0]:
            latest[s.sku] = (s.as_of, cur[1] + float(s.on_hand_qty))
    return {k: v[1] for k, v in latest.items()}


def _dag(confounders: list[str], roles: list[str]) -> list[list[str]]:
    edges = [["promo", r] for r in roles]
    for c in confounders:
        edges.append([c, "promo"])
        edges += [[c, r] for r in roles]
    return edges


def _assumptions(adjustment: list[str], threshold: float) -> list[str]:
    a = [
        f"Treatment: a day on which the target sold at least {threshold:.0%} below its median effective price. Days "
        "without a target sale keep the previous day's status.",
        "Outcomes: units sold per day of the target, its substitute and its complement.",
        "Identification: no unmeasured common cause of promotion timing and demand beyond the adjustment set "
        f"({', '.join(adjustment) or 'none'}). This cannot be tested from the data; the user must confirm it.",
        "No interference between days (a promotion does not shift demand into neighbouring days).",
        "The effect is averaged over the observed promoted days; it may differ for other discount depths or seasons.",
    ]
    if "traffic_proxy" in adjustment:
        a.append("The traffic proxy may itself respond to the promotion; adjusting for it can then understate the "
                 "effect.")
    return a


def _design_reference(state, roles: dict[str, str]) -> dict | None:
    """For the synthetic ABC Retail demo, show the generator's design parameters next to the estimates."""
    if not state.is_synthetic:
        return None
    from app.services.synthetic import abc_retail as g

    if roles.get("target") != "SKU-A":
        return None
    eff = {"target": g.CAUSAL["own_effect_pct"], "substitute": g.CAUSAL["substitute_effect_pct"],
           "complement": g.CAUSAL["complement_effect_pct"]}
    sku = {"target": "SKU-A", "substitute": g.SUBSTITUTE["SKU-A"], "complement": g.COMPLEMENT["SKU-A"]}
    return {"effect_pct": {r: eff[r] * 100 for r in roles if roles[r] == sku[r]},
            "caveat": "Generator design parameters: multipliers on the quantity of each order line during promotion "
                      "weeks. The generator also adds SKU-A to about half of the promotion-week orders that lack it, "
                      "so the true effect on daily SKU-A units is larger than +45 % and is not known exactly."}

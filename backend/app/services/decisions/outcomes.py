"""Outcome evaluation: what the decision predicted versus what was realised, and the attributable parts.

Two kinds of evaluation, each labelled:

**SIMULATED.** The decision's orders, as executed so far, are replayed in the SimPy simulator under a scenario. The
reorder-point baseline policy is replayed on the same random draws (common random numbers). The report compares:
* the decision with its own prediction;
* the decision with the baseline, as paired per-run differences with a 95 % interval.

**OBSERVED.** The organization's committed data after the plan start (sales, cash balances, stock snapshots) is
compared with the prediction over the observed part of the horizon. The gap in cash and units sold is split into
parts by deterministic replays:
1. the prediction (planned orders, forecast demand);
2. **execution effect**: the executed orders, still on forecast demand;
3. **demand effect**: the executed orders on the observed demand;
4. **unexplained**: the rest (prices, other cash movements, data the model does not see).

The reorder-point baseline replayed on the same observed demand gives a matched, simulated comparison. That
comparison is a counterfactual from the model, not an observation, and it is labelled so.

Neither kind attributes the whole difference to the decision; the caveat is part of every result.
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import UTC, date, datetime

import numpy as np

from app.services.planner.evaluate import evaluate, reorder_point_orders
from app.services.planner.problem import Problem, Settings
from app.services.planner.simulate import SCENARIOS, _draws, _run

ENGINE_VERSION = "c5-outcomes-1"
CAVEAT = ("A difference between predicted and realised outcomes is not the causal effect of the decision alone. The "
          "parts shown are separated by replaying the model; whatever the model cannot explain is reported as "
          "unexplained.")
BASE = SCENARIOS["base"]


def _empty_draws() -> dict:
    return {"po_delay": {}, "po_share": {}, "ar_delay": {}, "sale_delay": {}}


def _with_execution(draws: dict, ex: dict, sc_delay: int) -> dict:
    d = {k: dict(v) for k, v in draws.items()}
    for k, v in ex["po_delay"].items():  # an observed receipt replaces the scenario's delay for that order
        d["po_delay"][k] = v - sc_delay
    d["po_share"].update(ex["po_share"])
    return d


def _ci(diff: np.ndarray) -> dict:
    n = len(diff)
    mean = float(diff.mean())
    if n < 2:
        return {"mean": mean, "low": None, "high": None, "n": n}
    half = 1.96 * float(diff.std(ddof=1)) / math.sqrt(n)
    return {"mean": mean, "low": mean - half, "high": mean + half, "n": n}


def _run_metrics(r: dict) -> dict:
    return {"profit": r["profit"], "fill_rate": r["fill_rate"], "lowest_cash": r["lowest_cash"],
            "end_cash": r["end_cash"], "breach_days": r["breach_days"], "lost_units": r["lost_units"]}


def predicted(record: dict) -> dict:
    m = record["plan"]["metrics"]
    return {"profit": m["contribution"], "fill_rate": m["fill_rate"], "lowest_cash": m["lowest_cash"],
            "end_cash": m["end_cash"], "breach_days": m["breach_days"], "lost_units": m["lost_units"]}


def simulated(p: Problem, record: dict, ex: dict, *, scenario: str, runs: int, seed: int) -> dict:
    st = Settings(**record["plan"]["settings"])
    sc = SCENARIOS[scenario]
    base_orders = reorder_point_orders(p)
    dec, bl = [], []
    for r in range(runs):
        rng = np.random.default_rng([seed, 70, r])
        shift = sc.demand_shift + (float(rng.normal(0, 0.15)) if sc.random_mix else 0.0)
        demand = {it.sku: rng.poisson(np.maximum(np.asarray(it.demand) * (1 + shift), 0)) for it in p.items}
        draws = _draws(p, sc, rng, ex["orders"])
        dec.append(_run(p, ex["orders"], st, sc, demand, _with_execution(draws, ex, sc.delay_days), replan=False))
        bl.append(_run(p, base_orders, st, sc, demand, draws, replan=False))
    keys = ["profit", "fill_rate", "lowest_cash", "end_cash", "breach_days", "lost_units"]
    mean = lambda rs, k: float(np.mean([x[k] for x in rs]))  # noqa: E731
    pred = predicted(record)
    realised = {k: mean(dec, k) for k in keys}
    baseline = {k: mean(bl, k) for k in keys}
    paired = {k: _ci(np.array([a[k] - b[k] for a, b in zip(dec, bl, strict=True)])) for k in keys}
    breach_runs = float(np.mean([x["breach_days"] > 0 for x in dec]))
    if breach_runs > 0:
        verdict = "CASH_RESERVE_BREACHED"
    elif realised["profit"] >= 0.95 * pred["profit"] and realised["fill_rate"] >= pred["fill_rate"] - 0.05:
        verdict = "MET_PREDICTION"
    else:
        verdict = "BELOW_PREDICTION"
    return {
        "engine_version": ENGINE_VERSION, "kind": "SIMULATED", "label": "SIMULATED", "verdict": verdict,
        "scenario": {"key": sc.key, "name": sc.name}, "runs": runs, "seed": seed,
        "execution": ex["status"], "events_recorded": ex["events_recorded"],
        "predicted": pred, "realised": realised, "baseline": baseline,
        "vs_prediction": {k: realised[k] - pred[k] for k in keys},
        "vs_baseline": paired, "runs_with_breach": breach_runs,
        "cash_p50": np.percentile(np.array([x["cash_path"] for x in dec]), 50, axis=0).round(2).tolist(),
        "baseline_cash_p50": np.percentile(np.array([x["cash_path"] for x in bl]), 50, axis=0).round(2).tolist(),
        "predicted_cash": record["plan"]["series"]["cash"], "cash_floor": record["plan"]["series"]["cash_floor"],
        "baseline_policy": "Reorder-point rule (s, S) replayed on the same demand and disruption draws",
        "method": "SimPy replay of the executed orders; Poisson demand around the forecast; paired differences with "
                  "a normal-approximation 95 % interval over runs.",
        "caveat": CAVEAT,
    }


# ---------- observed ----------

def _after(ts: datetime, cutoff: datetime) -> bool:
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    return ts > cutoff


def load_observations(state, p: Problem, cutoff: datetime) -> dict:
    """Sales units per product and day, cash balances and stock snapshots inside the plan horizon.

    Only records imported after ``cutoff`` (when the plan was made) count as observations: the plan's own inputs,
    such as the opening stock snapshot dated on the plan start, are not outcomes.
    """
    start, H = p.start, p.horizon
    if cutoff.tzinfo is None:
        cutoff = cutoff.replace(tzinfo=UTC)
    skus = {it.sku for it in p.items}
    day = lambda dt: (dt - start).days  # noqa: E731
    inside = lambda d: 0 <= d < H  # noqa: E731
    new = lambda r: _after(r.created_at, cutoff)  # noqa: E731
    so = {o.so_number: o.order_date for o in state.sales_orders if new(o)}
    sales: dict[str, dict[int, float]] = defaultdict(lambda: defaultdict(float))
    dates: list[int] = []
    synthetic: list[bool] = []  # of the records used as observations
    for ln in state.so_lines:
        dt = so.get(ln.so_number)
        if dt is None or ln.sku not in skus or not inside(day(dt)):
            continue
        sales[ln.sku][day(dt)] += float(ln.quantity)
        dates.append(day(dt))
        synthetic.append(ln.is_synthetic)
    for o in state.sales_orders:  # an order date inside the window counts as observed even for other products
        if new(o) and inside(day(o.order_date)):
            dates.append(day(o.order_date))
    cash = {}
    for c in state.cash:
        if new(c) and inside(day(c.as_of)):
            cash[day(c.as_of)] = float(c.amount)
            dates.append(day(c.as_of))
            synthetic.append(c.is_synthetic)
    stock: dict[str, dict[int, float]] = defaultdict(lambda: defaultdict(float))
    for s in state.inventory:
        if new(s) and s.sku in skus and inside(day(s.as_of)):
            stock[s.sku][day(s.as_of)] += float(s.on_hand_qty)
            dates.append(day(s.as_of))
            synthetic.append(s.is_synthetic)
    return {"last_day": max(dates) if dates else None,
            "sales": {k: dict(v) for k, v in sales.items()}, "cash": cash,
            "stock": {k: dict(v) for k, v in stock.items()}, "is_synthetic": any(synthetic)}


def observed(p: Problem, record: dict, ex: dict, obs: dict) -> dict:
    st = Settings(**record["plan"]["settings"])
    H = p.horizon
    base = {"engine_version": ENGINE_VERSION, "kind": "OBSERVED",
            "label": "OBSERVED" + (" (synthetic data)" if obs["is_synthetic"] else ""),
            "window": {"start": p.start.isoformat(), "horizon_days": H}, "caveat": CAVEAT,
            "execution": ex["status"], "events_recorded": ex["events_recorded"]}
    if obs["last_day"] is None:
        return {**base, "verdict": "NO_OBSERVATIONS", "coverage": 0.0,
                "message": f"No sales, cash or stock records for the plan period ({p.start.isoformat()} onwards) "
                           "have been imported since the plan was made. Upload data for the plan period and "
                           "evaluate again."}
    n = obs["last_day"] + 1
    fc = evaluate(p, record["plan"]["orders"], st)["series"]["demand"]
    forecast = {k: np.asarray(v, dtype=float) for k, v in fc.items()}
    # Only products with imported sales in the window use observed demand; a product with no sales rows was
    # probably not imported, so it is replayed on its forecast and reported as not observed.
    obs_skus = [k for k in forecast if obs["sales"].get(k)]
    realised = {k: np.array([obs["sales"][k].get(t, 0.0) if (t < n and k in obs_skus) else forecast[k][t]
                             for t in range(H)]) for k in forecast}
    planned_orders = record["plan"]["orders"]
    ex_draws = _with_execution(_empty_draws(), ex, 0)
    s0 = _run(p, planned_orders, st, BASE, forecast, _empty_draws(), replan=False)
    s1 = _run(p, ex["orders"], st, BASE, forecast, ex_draws, replan=False)
    s2 = _run(p, ex["orders"], st, BASE, realised, ex_draws, replan=False)
    sb = _run(p, reorder_point_orders(p), st, BASE, realised, _empty_draws(), replan=False)

    def sold(r, k=None):
        ks = [k] if k else obs_skus
        return float(sum(sum(r["sold_path"][x][:n]) for x in ks))

    obs_sold = {k: float(sum(v for d, v in obs["sales"][k].items() if d < n)) for k in obs_skus}
    waterfalls = []
    cash_days = sorted(d for d in obs["cash"] if d < n)
    if cash_days:
        k = cash_days[-1]
        steps = [s0["cash_path"][k], s1["cash_path"][k], s2["cash_path"][k], obs["cash"][k]]
        waterfalls.append({"metric": "cash", "day": k, "date": p.day(k).isoformat(), **_waterfall(steps)})
    if obs_skus:
        steps = [sold(s0), sold(s1), sold(s2), sum(obs_sold.values())]
        waterfalls.append({"metric": "units_sold", "day": n - 1, "date": p.day(n - 1).isoformat(),
                           "skus": obs_skus, **_waterfall(steps)})

    per_sku = []
    for it in p.items:
        k = it.sku
        snap = obs["stock"].get(k, {})
        sd = max((d for d in snap if d < n), default=None)
        per_sku.append({
            "sku": k, "name": it.name, "forecast_demand": float(forecast[k][:n].sum()),
            "observed": k in obs_skus, "observed_sales": obs_sold.get(k),
            "forecast_error": obs_sold[k] - float(forecast[k][:n].sum()) if k in obs_skus else None,
            "predicted_sold": sold(s0, k), "replayed_sold": sold(s2, k),
            "stock_date": p.day(sd).isoformat() if sd is not None else None,
            "predicted_stock": s0["stock_path"][k][sd] if sd is not None else None,
            "observed_stock": snap[sd] if sd is not None else None})
    return {
        **base, "verdict": "FULL_WINDOW" if n >= H else "PARTIAL_WINDOW", "coverage": n / H,
        "observed_days": n, "observed_through": p.day(n - 1).isoformat(),
        "waterfalls": waterfalls, "per_sku": per_sku,
        "cash_observed": [{"day": d, "date": p.day(d).isoformat(), "amount": obs["cash"][d]} for d in cash_days],
        "predicted_cash": s0["cash_path"][:n], "replayed_cash": s2["cash_path"][:n],
        "matched_baseline": {
            "label": "SIMULATED_COUNTERFACTUAL", "policy": "Reorder-point rule (s, S) on the same observed demand",
            "decision": {"units_sold": sold(s2), "end_cash": s2["cash_path"][n - 1],
                         "lowest_cash": min(s2["cash_path"][:n])},
            "baseline": {"units_sold": sold(sb), "end_cash": sb["cash_path"][n - 1],
                         "lowest_cash": min(sb["cash_path"][:n])}},
        "notes": ["Observed sales are what was sold, not what was demanded: unmet demand during a stockout is not "
                  "recorded, so demand is understated when stock ran out.",
                  "Days after the last observation are replayed on the forecast.",
                  "Products with no imported sales in the window are replayed on their forecast and marked not "
                  "observed; unit totals and the units waterfall cover observed products only."],
    }


def _waterfall(steps: list[float]) -> dict:
    p0, p1, p2, o = steps
    return {"predicted": p0, "execution_effect": p1 - p0, "demand_effect": p2 - p1, "unexplained": o - p2,
            "observed": o}


def start_of(record: dict) -> date:
    return date.fromisoformat(record["data"]["plan_start"])

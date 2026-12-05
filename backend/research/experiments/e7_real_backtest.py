"""E7 Replenishment backtest on real demand (Online Retail II and M5).

Question: when the plans are played against the demand that really happened, does NexusIQ still beat the baselines,
and does it keep the cash reserve?

At each origin day the policies see only the past: the forecast is the mean of the previous 8 weeks of real sales,
as in the app. Their orders are then played, without noise, against the next 28 days of real sales, at the real
average selling price of the previous 8 weeks. Selling prices and demand are real. Unit costs (the adapters' assumed
margin), supplier lead times and terms, opening stock (14 days of forecast) and cash (two levels) are assumptions,
so the results speak about decision quality on real demand patterns, not about the real firms' profits.
"""

from __future__ import annotations

import itertools

import numpy as np

from app.services.planner.problem import Item, Problem, Settings, Supplier, assumptions, default_order_cost
from app.services.planner.simulate import SCENARIOS, _run
from app.services.planner.evaluate import floor_cash
from research import real
from research.common import Experiment, ci, fmt, paired, rate, summary
from research.planning import CASH_PENALTY, POLICY_NAMES, policy_orders

DATASETS = {"online_retail_ii_completed": ("Online Retail II (UK wholesaler, GBP)", 30),
            "m5_completed": ("M5 Walmart store CA_1, FOODS_3 (USD)", 0)}
POLICIES = ["B0", "B1", "B2", "B4", "NexusIQ"]
HISTORY, HORIZON, STEP, GROUPS = 56, 28, 28, 5
# One cash level: with supplier terms of 30-60 days few payments fall inside a 28-day plan, so a second level gave
# identical results in a first run (and would only have duplicated cells).
CASH_LEVELS = {"tight": 0.4}
# admin cost per purchase-order line: the app's default for the dataset's currency (GBP 10, USD 12)


def _problem(s: dict, skus: list[str], t0: int, cash_level: float, lag: int) -> tuple[Problem, dict]:
    items, need = [], 0.0
    for sku in skus:
        hist = s["demand"][sku][t0 - HISTORY:t0]
        units = hist.sum()
        mu = float(units / HISTORY)
        price = float(s["value"][sku][t0 - HISTORY:t0].sum() / units) if units > 0 else s["list_price"][sku]
        cost = min(s["cost"][sku], price * 0.95)
        sup = s["supplier"][sku]
        items.append(Item(sku=sku, name=s["name"][sku], price=[price] * HORIZON, cost=cost,
                          on_hand=float(round(14 * mu)), demand=[mu] * HORIZON, supplier=sup,
                          lead=s["lead"][sup], terms=s["terms"][sup]))
        need += mu * HORIZON * cost
    reserve = round(0.25 * need, 2)
    p = Problem(start=real.day(s["start"], t0), horizon=HORIZON, items=items,
                suppliers={it.supplier: Supplier(it.supplier, None) for it in items},
                cash0=round(reserve + cash_level * need * 0.6, 2), min_cash=reserve, flows={}, collect_lag=lag)
    p.assumptions = assumptions(p)
    actual = {sku: s["demand"][sku][t0:t0 + HORIZON].copy() for sku in skus}
    return p, actual


def _play(p: Problem, orders: list[dict], actual: dict, st: Settings) -> dict:
    x = _run(p, orders, st, SCENARIOS["base"], actual, {"po_delay": {}, "po_share": {}, "ar_delay": {},
                                                         "sale_delay": {}}, replan=False)
    short = max(0.0, floor_cash(p, st) - x["lowest_cash"])
    return {"profit": x["profit"], "utility": x["profit"] - CASH_PENALTY * short, "fill_rate": x["fill_rate"],
            "lost_units": x["lost_units"], "breach": x["breach_days"] > 0, "shortfall": short}


def run(scale: str = "full", out_dir=None) -> dict:
    full = scale == "full"
    ex = Experiment("E7", "Replenishment backtest on real demand",
                    "Played against the demand that really happened, do NexusIQ plans beat the baselines and keep "
                    "the cash reserve?",
                    {"datasets": list(DATASETS), "history_days": HISTORY, "horizon_days": HORIZON,
                     "origin_step_days": STEP, "product_groups": GROUPS if full else 1, "cash_levels": CASH_LEVELS,
                     "policies": {k: POLICY_NAMES[k] for k in POLICIES}, "order_cost_per_line": "app default for the currency"},
                    )
    ex.label = real.LABEL_DEMAND
    cells, forecast_err = [], []
    for key, (title, lag) in DATASETS.items():
        f = real.folder(key)
        if f is None:
            continue
        s = real.completed_series(f)
        st = Settings(order_cost=default_order_cost(s["manifest"]["organization_currency"]))
        groups = [s["skus"][g::GROUPS] for g in range(GROUPS)] if full else [s["skus"][:4]]
        origins = list(range(HISTORY, s["days"] - HORIZON + 1, STEP))
        if not full:
            origins = origins[:1]
        for t0, (gi, skus), (cname, cl) in itertools.product(origins, enumerate(groups), CASH_LEVELS.items()):
            p, actual = _problem(s, skus, t0, cl, lag)
            row = {"dataset": key, "origin": p.start.isoformat(), "group": gi, "cash": cname, "policies": {}}
            for k in POLICIES:
                orders, how = policy_orders(k, p, st)
                row["policies"][k] = {**_play(p, orders, actual, st), "orders": len(orders),
                                      **{x: how[x] for x in ("status",) if x in how}}
            cells.append(row)
            if cname == "tight":  # forecast error once per origin and group
                for it in p.items:
                    a = float(actual[it.sku].sum())
                    forecast_err.append({"dataset": key, "abs_err": abs(it.mean_demand * HORIZON - a), "actual": a})
    if not cells:
        ex.status = "skipped: data/converted/*_completed not found (run the adapters and `complete` first)"
        ex.findings.append("Not run on this machine: the public datasets are not present.")
        return ex.finish(out_dir)
    ex.raw["cells"] = cells

    def col(k, f, ds=None, cash=None):
        return [f(c["policies"][k]) for c in cells if (ds is None or c["dataset"] == ds)
                and (cash is None or c["cash"] == cash)]

    for key, (title, _) in DATASETS.items():
        if not any(c["dataset"] == key for c in cells):
            continue
        rows = []
        for k in POLICIES:
            rows.append([POLICY_NAMES[k], ci(summary(col(k, lambda v: v["utility"], key)), 0),
                         ci(summary(col(k, lambda v: v["profit"], key)), 0),
                         ci(summary(col(k, lambda v: v["fill_rate"], key), (0, 1)), 1, pct=True),
                         ci(rate(col(k, lambda v: v["breach"], key)), 0, pct=True),
                         fmt(float(np.mean(col(k, lambda v: v["shortfall"], key))), 0)])
        n = sum(1 for c in cells if c["dataset"] == key)
        ex.table(f"{title}: policies on real demand ({n} cells = origins x product groups)",
                 ["Policy", "Utility", "Profit", "Fill rate", "Cells breaching reserve", "Mean largest shortfall"],
                 rows, note="Utility = profit - 5 x largest shortfall below the reserve. Profit uses assumed costs.")
        w = [e for e in forecast_err if e["dataset"] == key]
        wape = sum(e["abs_err"] for e in w) / max(1.0, sum(e["actual"] for e in w))
        ex.raw.setdefault("forecast_wape", {})[key] = wape

    comp = []
    for key, (title, _) in DATASETS.items():
        for base in ("B2", "B1", "B4"):
            for cash in CASH_LEVELS:
                a = col("NexusIQ", lambda v: v["utility"], key, cash)
                b = col(base, lambda v: v["utility"], key, cash)
                if not a:
                    continue
                pr = paired(a, b)
                comp.append([title, f"NexusIQ - {base}", cash, ci(pr, 0), f"{pr['wins']}/{pr['losses']}/{pr['ties']}",
                             fmt(pr["wilcoxon_p"], 3)])
    ex.table("Paired utility difference on real demand", ["Data", "Comparison", "Cash", "Mean [95 % CI]",
                                                          "Wins/losses/ties", "Wilcoxon p"], comp)

    for key, (title, _) in DATASETS.items():
        if key not in ex.raw.get("forecast_wape", {}):
            continue
        nx = col("NexusIQ", lambda v: v, key)
        b2 = col("B2", lambda v: v, key)
        d = paired([v["utility"] for v in nx], [v["utility"] for v in b2])
        br = rate([v["breach"] for v in nx])
        ex.findings.append(
            f"{title}: NexusIQ utility minus the reorder-point rule (B2) averaged {fmt(d['mean'], 0)} "
            f"[{fmt(d['ci_low'], 0)}, {fmt(d['ci_high'], 0)}] per cell ({d['wins']} wins, {d['losses']} losses). "
            f"NexusIQ breached the reserve in {br['k']}/{br['n']} cells. The 8-week mean forecast had a weighted "
            f"absolute error of {ex.raw['forecast_wape'][key]:.0%} over 28 days.")
    if not any(c["policies"][k]["breach"] for c in cells for k in POLICIES):
        ex.findings.append("No policy breached the cash reserve in any cell, including B4, which ignores cash: with "
                           "the assumed 30-60 day supplier terms almost no purchase is paid inside the 28-day "
                           "horizon, so the cash constraint did not bind and E7 says nothing about liquidity (E4 does).")
    ex.limitations += [
        "Demand and selling prices are real; unit costs, lead times, payment terms, opening stock and cash are "
        "assumptions (docs/DATASETS.md), so profits are not the real firms' profits.",
        "Plans are played once against the realised demand (no noise draws): one history per origin. Origins 28 days "
        "apart overlap in their 8-week history, so cells are not fully independent.",
        "Lost sales are counted when the plan's stock runs out; the real firms did ship those orders.",
        "Admin cost per order line is the app's default for the currency (GBP 10, USD 12), an assumption; it trades "
        "off order frequency against stock.",
        "B3 is omitted: without real open payables and receivables it is identical to NexusIQ here.",
    ]
    return ex.finish(out_dir)

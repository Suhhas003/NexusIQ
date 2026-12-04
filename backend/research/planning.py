"""Synthetic replenishment worlds and the planning policies compared in E4-E6.

A *world* is a small SME planning problem with known ground truth: products, suppliers, opening cash, a minimum
cash reserve and the open payables/receivables that the reconciled ledger (C1) would supply. Demand is Poisson
around a known daily rate. Policies see the world through different information sets:

* B0  Traditional BI      - descriptive KPIs only; no recommendation, so the status quo (no new orders) is scored.
* B1  Predictive only     - a demand forecast drives a weekly order-up-to quantity; no optimiser, no cash view.
* B2  Rule-based          - the classic (s, S) reorder-point rule (``reorder_point_orders``); ignores cash.
* B3  Predict-then-optimise - the CP-SAT optimiser on the forecast with stock, supplier and cash-balance
                              constraints, but without the ledger's scheduled payables and receivables.
* B4  Process-only        - the same optimiser on process data only: no financial constraints at all.
* NexusIQ full            - CP-SAT with the reconciled cash state (balance, reserve, payables, receivables),
                              its recommended alternative, and replanning during execution where stated.

All policies are scored on the *true* world in the C4 SimPy simulator with common random numbers.
"""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import date

import numpy as np

from app.services.planner import cpsat, engine
from app.services.planner.evaluate import floor_cash, reorder_point_orders
from app.services.planner.problem import Item, Problem, Settings, Supplier, assumptions, round_demand
from app.services.planner.simulate import SCENARIOS, _draws, _run

CASH_PENALTY = 5.0  # utility cost per rupee below the reserve (as in the C2 value-of-information model)
WORK_LIMIT = 6.0  # deterministic CP-SAT work budget per solve in experiments

POLICIES = ["B0", "B1", "B2", "B3", "B4", "NexusIQ"]
POLICY_NAMES = {
    "B0": "B0 Traditional BI (no recommendation)",
    "B1": "B1 Predictive only (forecast order-up-to)",
    "B2": "B2 Rule-based (reorder point)",
    "B3": "B3 Predict-then-optimise (no ledger flows)",
    "B4": "B4 Process-only optimiser (no financial constraints)",
    "NexusIQ": "NexusIQ full (reconciled cash state)",
}


def make_world(seed: int, *, n_items: int = 4, horizon: int = 28, cash_level: float = 1.0, payables: float = 0.5,
               receivables: float = 0.3, collect_lag: int = 14, terms_scale: float = 1.0) -> Problem:
    """``cash_level`` scales cash above the reserve relative to the horizon's purchase need; ``payables`` and
    ``receivables`` scale open ledger items relative to it; ``terms_scale`` scales supplier payment terms."""
    rng = np.random.default_rng([seed, 4242])
    items, need = [], 0.0
    for i in range(n_items):
        mu = float(rng.uniform(6, 24))
        price = float(rng.uniform(80, 300))
        cost = round(price * float(rng.uniform(0.5, 0.75)), 2)
        lead = int(rng.integers(2, 8))
        terms = int(round(float(rng.choice([7, 15, 30])) * terms_scale))
        sup = "S1" if i % 2 == 0 else "S2"
        on_hand = float(round(mu * float(rng.uniform(2, 8))))
        items.append(Item(sku=f"P{i + 1}", name=f"Product {i + 1}", price=[price] * horizon, cost=cost,
                          on_hand=on_hand, demand=[mu] * horizon, supplier=sup, lead=lead, terms=terms))
        need += mu * horizon * cost
    reserve = round(0.25 * need, -2)
    cash0 = round(reserve + cash_level * need * 0.6, -2)
    flows: dict[int, float] = {}
    for _ in range(4):  # open supplier invoices due in the first three weeks
        d = int(rng.integers(1, 21))
        flows[d] = flows.get(d, 0.0) - round(payables * need / 4, 2)
    for _ in range(4):  # open customer invoices
        d = int(rng.integers(3, horizon + 10))
        flows[d] = flows.get(d, 0.0) + round(receivables * need / 4, 2)
    sups = {s: Supplier(s, None) for s in ("S1", "S2")}
    p = Problem(start=date(2027, 1, 4), horizon=horizon, items=items, suppliers=sups, cash0=cash0, min_cash=reserve,
                flows=flows, collect_lag=collect_lag, is_synthetic=True, sources={"collect_lag": "synthetic"})
    p.assumptions = assumptions(p)
    return p


# ---------------------------------------------------------------- policies

def _solve(p: Problem, st: Settings) -> list[dict]:
    sol = cpsat.solve(p, st, work_limit=WORK_LIMIT)
    if sol.status in ("OPTIMAL", "FEASIBLE"):
        return sol.orders
    el = cpsat.solve(p, st, elastic=True, work_limit=WORK_LIMIT)
    return el.orders if el.status in ("OPTIMAL", "FEASIBLE") else []


def b1_forecast_order_up_to(p: Problem, review: int = 7) -> list[dict]:
    """Every ``review`` days, order the forecast demand over lead time + review period minus the stock position."""
    orders = []
    for it in p.items:
        d = round_demand(it.demand)
        level, on_order = float(it.on_hand), {}
        for t in range(p.horizon):
            level += on_order.pop(t, 0.0)
            level -= min(level, d[t])
            if t % review == 0 and t + it.lead <= p.horizon - 1:
                target = sum(d[t:t + it.lead + review])
                q = math.ceil(target - level - sum(on_order.values()))
                if q > 0:
                    orders.append({"sku": it.sku, "day": t, "qty": q})
                    on_order[t + it.lead] = on_order.get(t + it.lead, 0.0) + q
    return orders


def policy_orders(key: str, p: Problem, st: Settings | None = None) -> tuple[list[dict], dict]:
    """Orders a policy would place on world ``p`` (seen through its information set) and a note on how."""
    st = st or Settings()
    if key == "B0":
        return [], {"how": "no recommendation"}
    if key == "B1":
        return b1_forecast_order_up_to(p), {"how": "forecast order-up-to"}
    if key == "B2":
        return reorder_point_orders(p), {"how": "reorder point (s, S)"}
    if key == "B3":
        return _solve(replace(p, flows={}), st), {"how": "CP-SAT without ledger flows"}
    if key == "B4":
        return _solve(replace(p, flows={}, cash0=1e8, min_cash=0.0), st), {"how": "CP-SAT without cash"}
    if key == "NexusIQ":
        r = engine.optimize(p, st, work_limit=WORK_LIMIT)
        alt = next((a for a in r["alternatives"] if a["recommended"]), None)
        if alt is None:  # infeasible: the least-violation balanced plan, as the screen would show
            alt = next(a for a in r["alternatives"] if a["key"] == "balanced")
        orders = [{"sku": a["sku"], "day": a["day"], "qty": a["qty"]} for a in alt["orders"]] \
            if "orders" in alt else _orders_from_actions(alt)
        return orders, {"how": f"recommended alternative '{alt['key']}'", "status": r["status"],
                        "alternative": alt["key"]}
    raise KeyError(key)


# ---------------------------------------------------------------- scoring

def demand_draw(p: Problem, seed: int, run: int, shift: float = 0.0) -> dict[str, np.ndarray]:
    rng = np.random.default_rng([seed, 77, run])
    return {it.sku: rng.poisson(np.maximum(np.asarray(it.demand) * (1 + shift), 0)) for it in p.items}


def score(p: Problem, orders: list[dict], *, seed: int, runs: int, scenario: str = "base", replan: bool = False,
          st: Settings | None = None) -> dict:
    """Play ``orders`` on the true world ``runs`` times (common random numbers across policies via ``seed``)."""
    st = st or Settings()
    sc = SCENARIOS[scenario]
    floor = floor_cash(p, st)
    rows = []
    for r in range(runs):
        rng = np.random.default_rng([seed, 91, r])
        shift = sc.demand_shift + (float(rng.normal(0, 0.15)) if sc.random_mix else 0.0)
        demand = demand_draw(p, seed, r, shift)
        draws = _draws(p, sc, rng, orders)
        x = _run(p, orders, st, sc, demand, draws, replan=replan)
        short = max(0.0, floor - x["lowest_cash"])
        rows.append({"profit": x["profit"], "utility": x["profit"] - CASH_PENALTY * short,
                     "breach": x["breach_days"] > 0, "breach_days": x["breach_days"],
                     "lowest_cash_margin": x["lowest_cash"] - floor, "fill_rate": x["fill_rate"],
                     "lost_units": x["lost_units"], "replans": len(x["replans"]),
                     "terminal_breach": bool(x["terminal_breach"])})
    agg = {k: float(np.mean([r[k] for r in rows])) for k in
           ("profit", "utility", "breach_days", "lowest_cash_margin", "fill_rate", "lost_units", "replans")}
    agg["breach_share"] = float(np.mean([r["breach"] for r in rows]))
    agg["any_breach"] = agg["breach_share"] > 0
    agg["worst_utility"] = float(min(r["utility"] for r in rows))
    return agg

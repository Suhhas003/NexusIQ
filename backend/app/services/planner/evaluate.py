"""Deterministic evaluation of a purchase plan on expected demand.

Independent of the solver: it replays the orders day by day and checks every constraint, so a CP-SAT solution is
verified rather than trusted, and plans not produced by the solver (the reorder-point baseline, a replanned
sequence) are scored the same way.
"""

from __future__ import annotations

import math
from collections import defaultdict

from app.services.planner.problem import Problem, Settings, round_demand


def floor_cash(p: Problem, st: Settings) -> float:
    return p.min_cash * (1 + st.cash_buffer)


def holding_per_day(cost: float, st: Settings) -> float:
    return cost * st.holding_rate / 365


def evaluate(p: Problem, orders: list[dict], st: Settings) -> dict:  # noqa: C901 - one pass per constraint family
    H, c = p.horizon, p.collect_lag
    floor = floor_cash(p, st)
    by_sku = {it.sku: it for it in p.items}
    arrive: dict = defaultdict(float)
    pay: dict = defaultdict(float)
    spend = 0.0
    lines = 0
    for o in orders:
        if o["qty"] <= 0:
            continue
        it = by_sku[o["sku"]]
        arrive[(it.sku, o["day"] + it.lead)] += o["qty"]
        pay[o["day"] + it.lead + it.terms] += o["qty"] * it.cost
        spend += o["qty"] * it.cost
        lines += 1
    for it in p.items:
        for day, qty in it.pipeline:
            arrive[(it.sku, day)] += round(qty)
            pay[day + it.terms] += qty * it.cost

    inv = {it.sku: [0.0] * H for it in p.items}
    sales = {it.sku: [0] * H for it in p.items}
    demand = {it.sku: round_demand(it.demand) for it in p.items}
    collect: dict = defaultdict(float)
    revenue = holding = 0.0
    for it in p.items:
        level = float(math.floor(it.on_hand))
        for t in range(H):
            level += arrive[(it.sku, t)]
            s = min(int(level), demand[it.sku][t]) if level >= 0 else 0
            level -= s
            sales[it.sku][t], inv[it.sku][t] = s, level
            collect[t + c] += s * it.price[t]
            revenue += s * it.price[t]
            holding += level * holding_per_day(it.cost, st)

    cash, bal = [], p.cash0
    for t in range(H):
        bal += p.flows.get(t, 0.0) + collect[t] - pay[t]
        cash.append(bal)
    after = (sum(v for d, v in p.flows.items() if d >= H) + sum(v for d, v in collect.items() if d >= H)
             - sum(v for d, v in pay.items() if d >= H))
    terminal = cash[-1] + after

    lost_units = {k: sum(demand[k]) - sum(sales[k]) for k in demand}
    lost_value = sum(lost_units[it.sku] * it.price[0] for it in p.items)
    penalty = sum((demand[it.sku][t] - sales[it.sku][t]) * it.price[t] * st.shortage_penalty
                  for it in p.items for t in range(H))
    end_value = sum(inv[it.sku][-1] * it.cost for it in p.items)
    cover_short = {it.sku: max(st.cover_days * it.mean_demand - inv[it.sku][-1], 0.0) for it in p.items}
    order_cost = lines * st.order_cost
    contribution = revenue - spend + end_value - holding - order_cost
    objective = contribution - penalty - sum(cover_short[it.sku] * (it.price[-1]) for it in p.items)

    checks = []
    breach = [t for t in range(H) if cash[t] < floor - 0.5]
    checks.append({"constraint": "minimum_cash", "passed": not breach,
                   "detail": (f"Cash stays at or above {floor:,.0f} every day; lowest {min(cash):,.0f} on day "
                              f"{cash.index(min(cash))}" if not breach else
                              f"Cash below {floor:,.0f} on {len(breach)} day(s) from day {breach[0]}; lowest "
                              f"{min(cash):,.0f}"),
                   "days": breach})
    checks.append({"constraint": "liquidity_at_horizon_end", "passed": terminal >= floor - 0.5,
                   "detail": f"Cash + later receivables - later payables at the horizon end: {terminal:,.0f} "
                             f"(needs {floor:,.0f})"})
    neg = [k for k, v in inv.items() if min(v) < -1e-9]
    checks.append({"constraint": "non_negative_inventory", "passed": not neg,
                   "detail": "Stock never negative" if not neg else f"Negative stock for {', '.join(neg)}"})
    fill, svc_fail = {}, []
    for it in p.items:
        tot, sold = sum(demand[it.sku]), sum(sales[it.sku])
        fill[it.sku] = sold / tot if tot else 1.0
        if sold < service_need(it, demand[it.sku], st.service_level):
            svc_fail.append(f"{it.sku} {fill[it.sku]:.0%}")
    checks.append({"constraint": "service_level", "passed": not svc_fail,
                   "detail": (f"Every product fills at least {st.service_level:.0%} of the demand that an order "
                              "could still serve" if not svc_fail else "Below target: " + ", ".join(svc_fail))})
    cap_fail = []
    week_use: dict = defaultdict(float)
    for o in orders:
        week_use[(by_sku[o["sku"]].supplier, o["day"] // 7)] += o["qty"]
    for (sup, w), q in week_use.items():
        cap = p.suppliers[sup].capacity_week
        if cap is not None and q > cap + 1e-9:
            cap_fail.append(f"{sup} week {w}: {q:,.0f} > {cap:,.0f}")
    checks.append({"constraint": "supplier_capacity", "passed": not cap_fail,
                   "detail": "Within declared weekly capacity" if not cap_fail else "; ".join(cap_fail)})
    late = [o for o in orders if o["qty"] > 0 and o["day"] + by_sku[o["sku"]].lead > H - 1]
    checks.append({"constraint": "lead_time_precedence", "passed": not late,
                   "detail": "Every order arrives within the horizon, after its lead time" if not late else
                   f"{len(late)} order(s) cannot arrive inside the horizon"})
    if st.budget is not None:
        checks.append({"constraint": "approved_budget", "passed": spend <= st.budget + 0.5,
                       "detail": f"Spend {spend:,.0f} of {st.budget:,.0f}"})

    tot_d = sum(sum(v) for v in demand.values())
    return {
        "feasible": all(ch["passed"] for ch in checks),
        "checks": checks,
        "metrics": {
            "revenue": revenue, "purchase_spend": spend, "order_lines": lines, "holding_cost": holding,
            "ordering_cost": order_cost, "end_stock_value": end_value, "contribution": contribution,
            "shortage_penalty": penalty, "objective": objective, "lowest_cash": min(cash),
            "lowest_cash_day": cash.index(min(cash)), "end_cash": cash[-1], "terminal_liquidity": terminal,
            "cash_floor": floor, "breach_days": len(breach), "fill_rate": (tot_d - sum(lost_units.values())) / tot_d
            if tot_d else 1.0, "lost_units": sum(lost_units.values()), "lost_sales_value": lost_value,
        },
        "fill_by_sku": fill,
        "lost_by_sku": lost_units,
        "series": {"cash": cash, "inventory": inv, "sales": sales, "demand": demand},
    }


def unavoidable_shortfall(it, demand: list[int]) -> int:
    """Units that will be lost whatever is ordered now: demand before the earliest possible delivery beyond the stock
    on hand and on order by then (selling while stock lasts)."""
    level = math.floor(it.on_hand)
    lost = 0
    arrivals: dict = defaultdict(int)
    for day, q in it.pipeline:
        arrivals[day] += round(q)
    for t in range(min(it.lead + 1, len(demand))):
        level += arrivals[t]
        s = min(level, demand[t])
        lost += demand[t] - s
        level -= s
    return lost


def service_need(it, demand: list[int], service_level: float) -> int:
    """Minimum units to sell over the horizon: the service level applied to the demand an order can still serve."""
    return math.ceil(service_level * (sum(demand) - unavoidable_shortfall(it, demand)) - 1e-9)


def reorder_point_orders(p: Problem, review_days: int = 7, cover_days: int = 21) -> list[dict]:
    """Baseline B-rule: a classic (s, S) policy that ignores cash and capacity. Each day, if stock on hand plus on
    order falls to the demand over lead time + review period, order up to the demand over lead time + cover days."""
    orders = []
    for it in p.items:
        d = round_demand(it.demand)
        m = it.mean_demand
        on_order: dict = defaultdict(float)
        for day, q in it.pipeline:
            on_order[day] += q
        level = it.on_hand
        for t in range(p.horizon):
            level += on_order.pop(t, 0.0)
            level -= min(level, d[t])
            position = level + sum(on_order.values())
            if t + it.lead <= p.horizon - 1 and position <= m * (it.lead + review_days):
                q = math.ceil(m * (it.lead + cover_days) - position)
                if q > 0:
                    orders.append({"sku": it.sku, "day": t, "qty": q})
                    on_order[t + it.lead] += q
    return orders

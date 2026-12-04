"""OR-Tools CP-SAT replenishment model.

Decision variables, per product i and day t of the horizon:
  q[i,t]  integer units ordered (only on days whose delivery lands inside the horizon),
  y[i,t]  1 if an order line is placed, s[i,t] units sold, inv[i,t] closing stock.

Hard constraints: stock balance with lead times (inv = inv_prev + arrivals - sales, inv >= 0, sales <= demand);
end-of-day cash >= floor, with collections ``collect_lag`` days after each sale and supplier payments at arrival +
terms; liquidity at the horizon end (cash + later receivables - later payables) >= floor; supplier weekly capacity;
optional purchase budget; per-product fill rate >= service level over the horizon, net of the shortfall that no
order can prevent (demand before the earliest possible delivery beyond the stock already on hand or on order).

Holding stock back gains nothing under these constraints, and selling while stock lasts (what the evaluator does)
collects cash no later than the model's own sales schedule, so the evaluator's checks are at least as favourable as
the model's; the evaluator's verdict is the one reported.

Objective (maximised): revenue - purchases + closing stock at cost - holding - ordering cost - goodwill penalty on lost
units - a soft penalty for ending below the cover target. Money is scaled by 10,000 so the model is integral and holding cost per unit-day stays exact enough.

When the hard model is infeasible the same model is solved with slack variables, lexicographically: first the least
cash shortfall, then the least service shortfall, then the best objective. The non-zero slacks are the explanation.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

from ortools.sat.python import cp_model

from app.services.planner.evaluate import floor_cash, holding_per_day, service_need
from app.services.planner.problem import Problem, Settings, round_demand

SCALE = 10_000  # 1/10000 of the currency unit: holding cost per unit-day stays precise
BIG = 10**15
REL_GAP = 5e-4  # stop when within 0.05 % of the proven bound (the gap is reported)


@dataclass
class Solution:
    status: str  # OPTIMAL | FEASIBLE | INFEASIBLE | UNKNOWN
    orders: list[dict]
    objective: float | None
    seconds: float
    elastic: bool = False
    gap: float | None = None  # relative distance to the best proven bound
    cash_shortfall: dict[int, float] = field(default_factory=dict)  # day -> amount below the floor
    terminal_shortfall: float = 0.0
    service_shortfall: dict[str, int] = field(default_factory=dict)  # sku -> units short of the service target


def _m(x: float) -> int:
    return int(round(x * SCALE))


def solve(p: Problem, st: Settings, *, elastic: bool = False, work_limit: float = 20.0, seed: int = 0) -> Solution:
    t0 = time.perf_counter()
    m = cp_model.CpModel()
    H, c = p.horizon, p.collect_lag
    floor = _m(floor_cash(p, st))
    q, y, s, inv = {}, {}, {}, {}
    arrivals_q: dict = {}
    payments: dict[int, list] = {}
    pay_const: dict[int, int] = {}
    demand = {it.sku: round_demand(it.demand) for it in p.items}
    for i, it in enumerate(p.items):
        cap = p.suppliers[it.supplier].capacity_week
        qmax = int(cap) if cap is not None else max(int(math.ceil((sum(it.demand) + st.cover_days * it.mean_demand)
                                                                   * 2)), 1)
        cover = int(math.ceil(st.cover_days * it.mean_demand))
        for t in range(H):
            if t + it.lead <= H - 1:
                # never useful to order more than the demand left after arrival plus the end cover target
                ub = min(qmax, sum(demand[it.sku][t + it.lead:]) + cover)
                if ub <= 0:
                    continue
                q[i, t] = m.NewIntVar(0, ub, f"q_{i}_{t}")
                y[i, t] = m.NewBoolVar(f"y_{i}_{t}")
                m.Add(q[i, t] <= ub * y[i, t])
                m.Add(q[i, t] >= 1).OnlyEnforceIf(y[i, t])
                arrivals_q.setdefault((i, t + it.lead), []).append(q[i, t])
                payments.setdefault(t + it.lead + it.terms, []).append((_m(it.cost), q[i, t]))
        for day, qty in it.pipeline:
            pay_const[day + it.terms] = pay_const.get(day + it.terms, 0) + _m(qty * it.cost)
        level_prev = None
        pipe = {}
        for day, qty in it.pipeline:
            pipe[day] = pipe.get(day, 0) + int(round(qty))
        for t in range(H):
            s[i, t] = m.NewIntVar(0, demand[it.sku][t], f"s_{i}_{t}")
            inv[i, t] = m.NewIntVar(0, 10**9, f"inv_{i}_{t}")
            prev = int(math.floor(it.on_hand)) if level_prev is None else level_prev
            m.Add(inv[i, t] == prev + pipe.get(t, 0) + sum(arrivals_q.get((i, t), [])) - s[i, t])
            level_prev = inv[i, t]

    # cash
    cash_short = {}
    cash = []
    bal = _m(p.cash0)
    expr = bal
    for t in range(H):
        expr = expr + _m(p.flows.get(t, 0.0)) - pay_const.get(t, 0)
        if t - c >= 0:
            expr = expr + sum(_m(it.price[t - c]) * s[i, t - c] for i, it in enumerate(p.items))
        expr = expr - sum(k * v for k, v in payments.get(t, []))
        cv = m.NewIntVar(-BIG, BIG, f"cash_{t}")
        m.Add(cv == expr)
        cash.append(cv)
        expr = cv
        if elastic:
            cash_short[t] = m.NewIntVar(0, BIG, f"cs_{t}")
            m.Add(cv + cash_short[t] >= floor)
        else:
            m.Add(cv >= floor)
    after = (_m(sum(v for d, v in p.flows.items() if d >= H))
             + sum(_m(it.price[t]) * s[i, t] for i, it in enumerate(p.items) for t in range(H) if t + c >= H)
             - sum(k * v for d, lst in payments.items() if d >= H for k, v in lst)
             - sum(v for d, v in pay_const.items() if d >= H))
    term_short = m.NewIntVar(0, BIG, "ts") if elastic else 0
    m.Add(cash[-1] + after + term_short >= floor)

    # supplier capacity per week of order placement
    for code, sup in p.suppliers.items():
        if sup.capacity_week is None:
            continue
        for w in range((H + 6) // 7):
            vs = [q[i, t] for i, it in enumerate(p.items) if it.supplier == code for t in range(7 * w, 7 * w + 7)
                  if (i, t) in q]
            if vs:
                m.Add(sum(vs) <= int(sup.capacity_week))
    if st.budget is not None:
        m.Add(sum(_m(it.cost) * q[i, t] for (i, t) in q for it in [p.items[i]]) <= _m(st.budget))

    # service level after the earliest possible delivery
    svc_short = {}
    for i, it in enumerate(p.items):
        need = service_need(it, demand[it.sku], st.service_level)
        sold = sum(s[i, t] for t in range(H))
        if elastic:
            svc_short[i] = m.NewIntVar(0, max(need, 0), f"ss_{i}")
            m.Add(sold + svc_short[i] >= need)
        else:
            m.Add(sold >= need)

    # objective
    obj = []
    cover_short = {}
    for i, it in enumerate(p.items):
        hold = _m(holding_per_day(it.cost, st))
        for t in range(H):
            obj.append(_m(it.price[t]) * s[i, t])
            obj.append(-hold * inv[i, t])
            obj.append(-_m(it.price[t] * st.shortage_penalty) * (demand[it.sku][t] - s[i, t]))
            if (i, t) in q:
                obj.append(-_m(it.cost) * q[i, t])
                obj.append(-_m(st.order_cost) * y[i, t])
        obj.append(_m(it.cost) * inv[i, H - 1])
        target = int(math.ceil(st.cover_days * it.mean_demand))
        cover_short[i] = m.NewIntVar(0, max(target, 0), f"cov_{i}")
        m.Add(inv[i, H - 1] + cover_short[i] >= target)
        obj.append(-_m(it.price[-1]) * cover_short[i])
    profit = sum(obj)

    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1  # single worker + fixed seed: the same inputs give the same plan
    solver.parameters.relative_gap_limit = REL_GAP
    solver.parameters.random_seed = seed
    solver.parameters.max_deterministic_time = work_limit  # deterministic budget: same inputs, same plan

    def run(objective, maximize: bool):
        if maximize:
            m.Maximize(objective)
        else:
            m.Minimize(objective)
        return solver.Solve(m)

    if elastic:
        cash_total = sum(cash_short.values()) + term_short
        r = run(cash_total, False)
        if r not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return Solution(solver.StatusName(r), [], None, time.perf_counter() - t0, elastic=True)
        m.Add(cash_total <= int(solver.ObjectiveValue()))
        svc_total = sum(_m(p.items[i].price[0]) * v for i, v in svc_short.items())
        r = run(svc_total, False)
        m.Add(svc_total <= int(solver.ObjectiveValue()))
    r = run(profit, True)
    status = solver.StatusName(r)
    if r not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return Solution(status, [], None, time.perf_counter() - t0, elastic=elastic)
    orders = [{"sku": p.items[i].sku, "day": t, "qty": int(solver.Value(v))} for (i, t), v in sorted(q.items())
              if solver.Value(v) > 0]
    obj, bound = solver.ObjectiveValue(), solver.BestObjectiveBound()
    gap = abs(bound - obj) / max(abs(obj), 1.0)
    sol = Solution(status, orders, obj / SCALE, time.perf_counter() - t0, elastic=elastic, gap=gap)
    if elastic:
        sol.cash_shortfall = {t: solver.Value(v) / SCALE for t, v in cash_short.items() if solver.Value(v) > 0}
        sol.terminal_shortfall = solver.Value(term_short) / SCALE
        sol.service_shortfall = {p.items[i].sku: int(solver.Value(v)) for i, v in svc_short.items()
                                 if solver.Value(v) > 0}
    return sol

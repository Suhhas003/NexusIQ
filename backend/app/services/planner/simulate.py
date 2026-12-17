"""SimPy stress test of a purchase plan, with optional replanning from the realised state.

Each run replays the horizon day by day as a discrete-event simulation:
* a delivery is a SimPy process that waits for its (possibly delayed) arrival and then adds the delivered share to
  stock and books the supplier payment at arrival + terms;
* each day, after the morning's deliveries, the plan's orders for that day are placed, realised demand (Poisson
  around the forecast, shifted by the scenario) is served from stock, sales are booked for collection after the
  collection lag (plus any scenario delay) and the day's cash movements are applied.

Contribution is counted as the plan's evaluator counts it: orders that were already open before the plan are
committed, so their cost is paid in cash but is not charged against the plan. One that is due inside the horizon but
still in transit at its end is valued at cost, so a delay is not mistaken for a loss of the goods.

Disruptions (``Scenario``): supplier delay, partial delivery, an order rejected by the supplier, late customer
collections and a demand shift. Both arms of a run (plan as made / with replanning) see the same random demand
(common random numbers), so their difference is due to replanning only.

Replanning: when something deviates from the plan (a delivery is late or short, an order is rejected, a receivable
is late, or demand runs more than 25 % off forecast), the remaining plan is projected from the realised state with
the deterministic evaluator. If the projection breaks a constraint, CP-SAT re-solves the rest of the horizon from
that state (the elastic model, so a least-violation plan is returned even when no plan is feasible). The replanner
is told new delivery and collection dates once a delay is detected, assumes later orders from a late supplier will
slip by the lateness seen so far, and rescales the demand forecast by the ratio of realised to forecast demand once a week has been observed.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, replace

import numpy as np
import simpy

from app.services.planner import cpsat
from app.services.planner.evaluate import evaluate, floor_cash, holding_per_day
from app.services.planner.problem import Problem, Settings

MAX_REPLANS = 3
REPLAN_WORK = 3.0  # deterministic solver budget per replan
SERVICE_TOLERANCE = 0.05


@dataclass
class Scenario:
    key: str
    name: str
    delay_days: int = 0  # extra days on every delivery (all suppliers, or ``suppliers``)
    delivered_share: float = 1.0  # share of each order actually delivered
    collection_delay: int = 0  # extra days before every customer receivable is collected
    demand_shift: float = 0.0  # +0.3 = demand 30 % above forecast
    reject_first_order: bool = False  # the supplier rejects the plan's first order
    random_mix: bool = False  # draw disruptions at random per order / receivable
    suppliers: tuple[str, ...] | None = None


SCENARIOS = {
    "base": Scenario("base", "No disruption (demand noise only)"),
    "supplier_delay": Scenario("supplier_delay", "Every delivery 7 days late", delay_days=7),
    "partial_delivery": Scenario("partial_delivery", "Suppliers deliver 60 % of each order", delivered_share=0.6),
    "order_rejected": Scenario("order_rejected", "Supplier rejects the first order", reject_first_order=True),
    "late_collection": Scenario("late_collection", "Customers pay 14 days late", collection_delay=14),
    "demand_surge": Scenario("demand_surge", "Demand 30 % above forecast", demand_shift=0.3),
    "demand_drop": Scenario("demand_drop", "Demand 30 % below forecast", demand_shift=-0.3),
    "combined": Scenario("combined", "Deliveries 7 days late, customers 14 days late, demand +15 %", delay_days=7,
                         collection_delay=14, demand_shift=0.15),
    "random_mix": Scenario("random_mix", "Random mix: 30 % of deliveries 3-10 days late, 20 % short, 30 % of "
                           "receivables 7-21 days late, demand ±15 %", random_mix=True),
}


def _run(p: Problem, orders: list[dict], st: Settings, sc: Scenario, demand: dict[str, np.ndarray],
         draws: dict, replan: bool) -> dict:  # noqa: C901 - the simulation is one sequential story
    H, lag = p.horizon, p.collect_lag
    items = {it.sku: it for it in p.items}
    floor = floor_cash(p, st)
    env = simpy.Environment()
    inv = {k: float(int(it.on_hand)) for k, it in items.items()}
    cash = [p.cash0]
    sched: dict[int, float] = defaultdict(float)  # realised cash movements by day
    delayed_due: set[int] = set()  # days on which an expected receivable did not arrive
    short_days: set[int] = set()
    seen_delay: dict[str, int] = {}  # supplier -> lateness observed so far
    for d, amt in p.flows.items():
        if amt > 0:
            delay = sc.collection_delay + draws["ar_delay"].get(d, 0)
            sched[d + delay] += amt
            if delay:
                delayed_due.add(d)
        else:
            sched[d] += amt
    plan: dict[int, list[dict]] = defaultdict(list)
    for o in orders:
        plan[o["day"]].append(dict(o))
    first = min(orders, key=lambda o: (o["day"], o["sku"])) if orders else None
    transit: list[dict] = []  # deliveries not yet arrived: sku, qty, eta (planned), eta_actual, share
    log, replans = [], []
    stats = defaultdict(float)
    sold_total = defaultdict(float)
    dem_total = defaultdict(float)
    cash_path = []
    sold_path: dict[str, list[float]] = defaultdict(list)  # units sold per product and day
    stock_path: dict[str, list[float]] = defaultdict(list)  # closing stock per product and day

    def delivery(rec):
        yield env.timeout(max(rec["eta_actual"] - env.now, 0))
        q = rec["qty"] * rec["share"]
        it = items[rec["sku"]]
        inv[rec["sku"]] += q
        sched[int(env.now) + it.terms] -= q * it.cost
        stats["purchases"] += q * it.cost
        rec["arrived"] = True
        transit.remove(rec)
        if rec["share"] < 1:
            short_days.add(int(env.now))
            log.append({"day": int(env.now), "event": f"{rec['sku']}: {q:.0f} of {rec['qty']:.0f} delivered"})

    for it in p.items:
        for day, q in it.pipeline:
            rec = {"sku": it.sku, "qty": q, "eta": day, "eta_actual": day + sc.delay_days, "share": 1.0, "po": True}
            transit.append(rec)
            env.process(delivery(rec))

    def place(o, t, idx):
        it = items[o["sku"]]
        if sc.reject_first_order and first is not None and o["sku"] == first["sku"] and t == first["day"] and idx == 0:
            log.append({"day": t, "event": f"Supplier {it.supplier} rejected the order for {o['qty']} {o['sku']}"})
            return "rejected"
        key = (o["sku"], t)
        delay = sc.delay_days + draws["po_delay"].get(key, 0)
        if sc.suppliers and it.supplier not in sc.suppliers:
            delay = draws["po_delay"].get(key, 0)
        share = min(sc.delivered_share, draws["po_share"].get(key, 1.0))
        rec = {"sku": o["sku"], "qty": float(o["qty"]), "eta": t + it.lead, "eta_actual": t + it.lead + delay,
               "share": share}
        transit.append(rec)
        env.process(delivery(rec))
        stats["order_lines"] += 1
        return None

    def projection(t):
        """The remaining problem as the planner sees it at the end of day t."""
        off = t + 1
        flows = {d - off: v for d, v in sched.items() if d >= off}
        pipe = defaultdict(list)
        for r in transit:
            pipe[r["sku"]].append((max(r["eta_actual"] - off, 0), r["qty"]))
        scale = {}
        for k, it in items.items():
            exp = sum(it.demand[: t + 1])
            ratio = dem_total[k] / exp if exp > 0 else 1.0
            scale[k] = ratio if t >= 6 and abs(ratio - 1) > 0.1 else 1.0  # only after a week of observations
        sub = p.shifted(off, on_hand={k: max(v, 0.0) for k, v in inv.items()}, cash=cash[-1], flows=flows,
                        pipeline=dict(pipe), demand_scale=scale, lead_extra=dict(seen_delay))
        rest = [{"sku": o["sku"], "day": d - off, "qty": o["qty"]} for d, lst in plan.items() if d >= off for o in lst
                if d - off + items[o["sku"]].lead <= sub.horizon - 1]
        return sub, rest

    def day_loop():
        for t in range(H):
            yield env.timeout(0.5 if t == 0 else 1.0)  # mid-day: after the morning's deliveries
            deviation = []
            for idx, o in enumerate(plan.get(t, [])):
                if place(o, t, idx) == "rejected":
                    deviation.append("order rejected")
            for k, it in items.items():
                d = float(demand[k][t])
                s = min(max(inv[k], 0.0), d)
                inv[k] -= s
                dem_total[k] += d
                sold_total[k] += s
                sold_path[k].append(s)
                stock_path[k].append(inv[k])
                stats["revenue"] += s * it.price[t]
                stats["holding"] += inv[k] * holding_per_day(it.cost, st)
                delay = sc.collection_delay + draws["sale_delay"].get(t, 0)
                sched[t + lag + delay] += s * it.price[t]
                if delay and s > 0:
                    delayed_due.add(t + lag)
            cash.append(cash[-1] + sched.pop(t, 0.0))
            cash_path.append(cash[-1])
            if not replan or t >= H - 2 or len(replans) >= MAX_REPLANS:
                continue
            late = [r for r in transit if r["eta"] == t]
            for r in late:  # the supplier announces the new date; later orders are assumed to slip as much
                sup = items[r["sku"]].supplier
                seen_delay[sup] = max(seen_delay.get(sup, 0), r["eta_actual"] - r["eta"])
            if late:
                deviation.append(f"{len(late)} delivery(ies) late")
            if t in short_days:
                deviation.append("short delivery")
            if t in delayed_due:
                deviation.append("collections late")
            tot_f = sum(sum(it.demand[: t + 1]) for it in p.items)
            if t >= 6 and tot_f > 0 and abs(sum(dem_total.values()) / tot_f - 1) > 0.25:
                deviation.append("demand off forecast")
            if not deviation:
                continue
            sub, rest = projection(t)
            if sub.horizon < 2:
                continue
            # re-solve only for a material problem: any cash, liquidity, capacity or budget breach, or a service level
            # more than 5 points below target (smaller misses are demand noise and would make the plan churn)
            proj = evaluate(sub, rest, replace(st, service_level=max(st.service_level - SERVICE_TOLERANCE, 0.0)))
            if proj["feasible"]:
                continue
            sol = cpsat.solve(sub, st, work_limit=REPLAN_WORK)
            if sol.status not in ("OPTIMAL", "FEASIBLE"):
                sol = cpsat.solve(sub, st, elastic=True, work_limit=REPLAN_WORK)
            new = evaluate(sub, sol.orders, st)
            for d in [d for d in plan if d > t]:
                del plan[d]
            for o in sol.orders:
                plan[o["day"] + t + 1].append({"sku": o["sku"], "day": o["day"] + t + 1, "qty": o["qty"]})
            replans.append({"day": t, "trigger": ", ".join(deviation),
                            "failed_checks": [c["constraint"] for c in proj["checks"] if not c["passed"]],
                            "new_plan_feasible": new["feasible"], "new_orders": len(sol.orders)})

    env.process(day_loop())
    env.run(until=H + 1)

    end_value = sum(max(v, 0.0) * items[k].cost for k, v in inv.items())
    later = sum(v for d, v in sched.items() if d >= H)
    # Every arrival was booked in stats["purchases"]. Adding back the open orders due inside the horizon makes them
    # cost-free when they arrive and worth their cost when they are late; later ones never enter the prediction.
    committed = sum(q * it.cost for it in p.items for day, q in it.pipeline if day < H)
    breach = [t for t, c in enumerate(cash_path) if c < floor - 0.5]
    tot_d, tot_s = sum(dem_total.values()), sum(sold_total.values())
    first_replan = replans[0]["day"] if replans else None
    return {
        "profit": stats["revenue"] - (stats["purchases"] - committed) + end_value - stats["holding"]
        - stats["order_lines"] * st.order_cost,
        "revenue": stats["revenue"], "lowest_cash": min(cash_path), "end_cash": cash_path[-1],
        "terminal_liquidity": cash_path[-1] + later, "terminal_breach": cash_path[-1] + later < floor - 0.5,
        "breach_days": len(breach),
        "first_breach_day": breach[0] if breach else None,
        "fill_rate": tot_s / tot_d if tot_d else 1.0, "lost_units": tot_d - tot_s,
        "replans": replans,
        "breach_after_replan": ((any(t > first_replan for t in breach) or cash_path[-1] + later < floor - 0.5)
                                if first_replan is not None else None),
        "cash_path": cash_path, "events": log[:20], "sold_path": dict(sold_path), "stock_path": dict(stock_path),
    }


def _draws(p: Problem, sc: Scenario, rng: np.random.Generator, orders: list[dict]) -> dict:
    out = {"po_delay": {}, "po_share": {}, "ar_delay": {}, "sale_delay": {}}
    if not sc.random_mix:
        return out
    for t in range(p.horizon):
        for it in p.items:
            if rng.random() < 0.3:
                out["po_delay"][(it.sku, t)] = int(rng.integers(3, 11))
            if rng.random() < 0.2:
                out["po_share"][(it.sku, t)] = float(rng.uniform(0.5, 0.9))
        if rng.random() < 0.3:
            out["sale_delay"][t] = int(rng.integers(7, 22))
    for d in p.flows:
        if rng.random() < 0.3:
            out["ar_delay"][d] = int(rng.integers(7, 22))
    return out


def stress(p: Problem, orders: list[dict], st: Settings, scenario_keys: list[str], *, runs: int = 5, seed: int = 0,
           replan: bool = True) -> list[dict]:
    """Run each scenario ``runs`` times; each run plays the plan as made and (if ``replan``) with replanning, on the
    same random demand and disruption draws."""
    out = []
    for k_idx, key in enumerate(scenario_keys):
        sc = SCENARIOS[key]
        arms = {"as_planned": [], "replanned": []}
        for r in range(runs):
            rng = np.random.default_rng([seed, k_idx, r])
            shift = sc.demand_shift + (float(rng.normal(0, 0.15)) if sc.random_mix else 0.0)
            demand = {it.sku: rng.poisson(np.maximum(np.asarray(it.demand) * (1 + shift), 0)) for it in p.items}
            draws = _draws(p, sc, rng, orders)
            arms["as_planned"].append(_run(p, orders, st, sc, demand, draws, replan=False))
            if replan:
                arms["replanned"].append(_run(p, orders, st, sc, demand, draws, replan=True))
        out.append({"scenario": key, "name": sc.name, "params": asdict(sc), "runs": runs,
                    "as_planned": summarise(arms["as_planned"]),
                    "replanned": summarise(arms["replanned"]) if replan else None})
    return out


def summarise(rs: list[dict]) -> dict | None:
    if not rs:
        return None
    prof = np.array([r["profit"] for r in rs])
    low = np.array([r["lowest_cash"] for r in rs])
    paths = np.array([r["cash_path"] for r in rs])
    replanned = [r for r in rs if r["replans"]]
    return {
        "profit_mean": float(prof.mean()), "profit_p05": float(np.percentile(prof, 5)),
        "profit_worst": float(prof.min()),
        "lowest_cash_p05": float(np.percentile(low, 5)), "lowest_cash_worst": float(low.min()),
        "breach_days_mean": float(np.mean([r["breach_days"] for r in rs])),
        "runs_with_breach": float(np.mean([r["breach_days"] > 0 for r in rs])),
        "runs_with_terminal_breach": float(np.mean([r["terminal_breach"] for r in rs])),
        "terminal_liquidity_worst": float(np.min([r["terminal_liquidity"] for r in rs])),
        "fill_rate_mean": float(np.mean([r["fill_rate"] for r in rs])),
        "fill_rate_worst": float(np.min([r["fill_rate"] for r in rs])),
        "lost_units_mean": float(np.mean([r["lost_units"] for r in rs])),
        "replans_mean": float(np.mean([len(r["replans"]) for r in rs])),
        "runs_replanned": len(replanned),
        "replan_success": (float(np.mean([not r["breach_after_replan"] for r in replanned])) if replanned else None),
        "cash_p05": np.percentile(paths, 5, axis=0).round(2).tolist(),
        "cash_p50": np.percentile(paths, 50, axis=0).round(2).tolist(),
        "example_replans": next((r["replans"] for r in rs if r["replans"]), []),
        "example_events": rs[0]["events"],
    }

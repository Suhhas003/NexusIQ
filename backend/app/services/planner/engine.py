"""C4 orchestration: plan alternatives, recommendation, fallback, infeasibility explanation, action sequence, and the
stress test. Pure functions of a ``Problem``; the API stores what they return."""

from __future__ import annotations

import importlib.metadata as md
from dataclasses import asdict, replace
from datetime import date, timedelta

from app.services.causal.engine import clean, content_hash  # noqa: F401 - re-exported for the API
from app.services.planner import cpsat, simulate
from app.services.planner.evaluate import evaluate, floor_cash, reorder_point_orders
from app.services.planner.problem import Item, Problem, Settings, Supplier, round_demand

ENGINE_VERSION = "c4-planner-1"
DEFAULT_SCENARIOS = ["base", "supplier_delay", "partial_delivery", "late_collection", "demand_surge", "combined"]

ALTERNATIVES = {
    "balanced": "Best contribution at the requested service level and minimum cash",
    "cash_conservative": "Keeps 20 % extra cash reserve; accepts a service level 10 points lower",
    "service_first": "Targets 99 % service with a three times higher shortage penalty",
}


def software() -> dict:
    out = {}
    for pkg in ("ortools", "simpy", "numpy"):
        try:
            out[pkg] = md.version(pkg)
        except md.PackageNotFoundError:
            out[pkg] = None
    return out


def alt_settings(base: Settings, key: str) -> Settings:
    if key == "cash_conservative":
        return replace(base, cash_buffer=base.cash_buffer + 0.2, service_level=max(base.service_level - 0.10, 0.5))
    if key == "service_first":
        return replace(base, service_level=max(base.service_level, 0.99), shortage_penalty=base.shortage_penalty * 3)
    return base


# ---------- serialisation (the stored problem is what a later stress test replays) ----------

def problem_to_dict(p: Problem) -> dict:
    d = asdict(p)
    d["start"] = p.start.isoformat()
    d["flows"] = {str(k): v for k, v in p.flows.items()}
    return d


def problem_from_dict(d: dict) -> Problem:
    d = dict(d)
    d["start"] = date.fromisoformat(d["start"])
    d["flows"] = {int(k): v for k, v in d["flows"].items()}
    d["items"] = [Item(**{**it, "pipeline": [tuple(x) for x in it["pipeline"]]}) for it in d["items"]]
    d["suppliers"] = {k: Supplier(**v) for k, v in d["suppliers"].items()}
    return Problem(**d)


# ---------- plan ----------

def actions(p: Problem, orders: list[dict], ev: dict) -> list[dict]:
    """The ordered action sequence: purchase orders and the supplier payments they create, then products for which
    the plan accepts lost sales or needs no order."""
    items = {it.sku: it for it in p.items}
    inv = ev["series"]["inventory"]
    out = []
    for o in sorted(orders, key=lambda o: (o["day"], o["sku"])):
        it = items[o["sku"]]
        arr, pay = o["day"] + it.lead, o["day"] + it.lead + it.terms
        before = inv[it.sku][arr - 1] if arr >= 1 else it.on_hand
        m = it.mean_demand or 1.0
        out.append({
            "day": o["day"], "date": p.day(o["day"]).isoformat(), "action": "place_purchase_order",
            "sku": it.sku, "name": it.name, "supplier": it.supplier, "qty": o["qty"], "amount": o["qty"] * it.cost,
            "arrival_day": arr, "arrival_date": p.day(arr).isoformat(), "payment_day": pay,
            "payment_date": p.day(pay).isoformat(),
            "rationale": f"Arrives with {max(before, 0):.0f} units left ({max(before, 0) / m:.1f} days of demand); "
                         f"covers about {o['qty'] / m:.0f} days. Paid {it.terms} days after arrival.",
        })
    for o in sorted(orders, key=lambda o: (o["day"] + items[o["sku"]].lead + items[o["sku"]].terms, o["sku"])):
        it = items[o["sku"]]
        pay = o["day"] + it.lead + it.terms
        out.append({"day": pay, "date": p.day(pay).isoformat(), "action": "pay_supplier", "sku": it.sku,
                    "name": it.name, "supplier": it.supplier, "qty": o["qty"], "amount": o["qty"] * it.cost,
                    "rationale": "Supplier invoice due (arrival + payment terms)"
                    + ("; after the plan horizon" if pay >= p.horizon else "")})
    ordered = {o["sku"] for o in orders}
    for it in p.items:
        lost = ev["lost_by_sku"][it.sku]
        if lost > 0:
            out.append({"day": None, "date": None, "action": "accept_shortfall", "sku": it.sku, "name": it.name,
                        "supplier": it.supplier, "qty": lost, "amount": lost * it.price[0],
                        "rationale": f"{lost:.0f} units of demand go unserved ({ev['fill_by_sku'][it.sku]:.0%} filled)"})
        elif it.sku not in ordered:
            out.append({"day": None, "date": None, "action": "no_order", "sku": it.sku, "name": it.name,
                        "supplier": it.supplier, "qty": 0, "amount": 0.0,
                        "rationale": "Stock on hand and on order covers the horizon and the end cover target"})
    return [{"seq": k + 1, **a} for k, a in enumerate(out)]


def explain(p: Problem, st: Settings, sol: cpsat.Solution) -> dict:
    """Why no plan meets every constraint, from the least-violation (elastic) solution."""
    floor = floor_cash(p, st)
    none = evaluate(p, [], st)
    no_order_breach = set(none["checks"][0]["days"])
    reasons, suggestions = [], []
    if sol.cash_shortfall:
        days = sorted(sol.cash_shortfall)
        worst = max(sol.cash_shortfall.values())
        inherent = [d for d in days if d in no_order_breach]
        if inherent:
            out = sorted(((d, v) for d, v in p.flows.items() if v < 0 and d <= max(inherent)), key=lambda x: x[1])[:5]
            reasons.append({
                "constraint": "minimum_cash", "inherent": True,
                "message": f"Even with no new orders, cash falls below {floor:,.0f} on {len(inherent)} day(s) "
                           f"from {p.day(inherent[0]).isoformat()} (shortfall up to {worst:,.0f}). Open payables due "
                           f"by then exceed cash on hand plus receivables.",
                "largest_payables": [{"date": p.day(d).isoformat(), "amount": -v} for d, v in out]})
            suggestions += ["Negotiate later due dates on the largest open payables", "Collect overdue receivables",
                            f"Lower the minimum cash reserve for this period to {floor - worst:,.0f} or less"]
        else:
            reasons.append({
                "constraint": "minimum_cash", "inherent": False,
                "message": f"Meeting the service level needs orders whose payments push cash below {floor:,.0f} on "
                           f"{len(days)} day(s) from {p.day(days[0]).isoformat()} (shortfall up to {worst:,.0f})."})
            suggestions += ["Accept a lower service level for low-margin products",
                            "Ask suppliers for longer payment terms", "Split orders into smaller, later deliveries"]
    if sol.terminal_shortfall > 0:
        reasons.append({"constraint": "liquidity_at_horizon_end", "inherent": None,
                        "message": f"Liquidity at the horizon end is {sol.terminal_shortfall:,.0f} short of "
                                   f"{floor:,.0f}."})
    for sku, units in sol.service_shortfall.items():
        it = next(i for i in p.items if i.sku == sku)
        d = sum(round_demand(it.demand))
        reasons.append({"constraint": "service_level", "inherent": None, "sku": sku,
                        "message": f"{sku} can fill at most about {max(d - units, 0) / d:.0%} of the demand an order "
                                   f"can still serve ({units} units short of {st.service_level:.0%}) within cash and "
                                   f"supplier capacity." if d else f"{sku}: no demand"})
    if any(r["constraint"] == "service_level" for r in reasons):
        suggestions.append("Prioritise high-margin products; accept shortfall on the rest")
    return {"reasons": reasons, "suggestions": list(dict.fromkeys(suggestions))}


def optimize(p: Problem, base: Settings, *, work_limit: float = 20.0) -> dict:
    alts = []
    for key, desc in ALTERNATIVES.items():
        st = alt_settings(base, key)
        sol = cpsat.solve(p, st, work_limit=work_limit)
        explanation = None
        if sol.status not in ("OPTIMAL", "FEASIBLE"):
            el = cpsat.solve(p, st, elastic=True, work_limit=work_limit)
            explanation = explain(p, st, el) if el.status in ("OPTIMAL", "FEASIBLE") else {
                "reasons": [{"constraint": "solver", "message": f"No plan found ({el.status})"}], "suggestions": []}
            orders, kind = el.orders, "least_violation"
            solver = {"status": sol.status, "elastic_status": el.status, "seconds": round(sol.seconds + el.seconds,
                                                                                            2), "gap": el.gap}
        else:
            orders, kind = sol.orders, "optimised"
            solver = {"status": sol.status, "seconds": round(sol.seconds, 2), "gap": sol.gap,
                      "objective": sol.objective}
        alts.append(_alternative(p, key, desc, st, orders, kind, solver, explanation))
    rule = reorder_point_orders(p)
    alts.append(_alternative(p, "reorder_point_baseline", "Baseline: reorder-point rule (not optimised; ignores cash "
                             "and capacity)", base, rule, "baseline", None, None))

    feasible = [a for a in alts if a["feasible"] and a["kind"] == "optimised"]
    rec = next((a for a in feasible if a["key"] == "balanced"), None) or (
        max(feasible, key=lambda a: a["metrics"]["objective"]) if feasible else None)
    # fallback: the most conservative feasible plan (highest lowest cash), other than the recommendation
    others = [a for a in feasible if rec is None or a["key"] != rec["key"]]
    fb = max(others, key=lambda a: (a["metrics"]["lowest_cash"], a["metrics"]["terminal_liquidity"])) if others \
        else None
    for a in alts:
        a["recommended"] = rec is not None and a["key"] == rec["key"]
        a["fallback"] = fb is not None and a["key"] == fb["key"]
    status = "FEASIBLE" if rec else "INFEASIBLE"
    return {
        "engine_version": ENGINE_VERSION, "status": status,
        "recommended": rec["key"] if rec else None, "fallback": fb["key"] if fb else None,
        "explanation": None if rec else next(a["explanation"] for a in alts if a["key"] == "balanced"),
        "alternatives": alts, "inputs": inputs_summary(p, base), "settings": asdict(base),
        "assumptions": p.assumptions, "warnings": p.warnings, "excluded": p.excluded,
        "demand_basis": p.demand_basis, "is_synthetic": p.is_synthetic,
        "label": "OPTIMISED_ON_FORECAST",
        "label_note": "Optimised on a predictive demand forecast" + (" with a C3 promotion effect" if
                                                                     "intervention" in p.sources else "")
        + "; robustness is shown by the stress test, not guaranteed.",
    }


def _alternative(p: Problem, key: str, desc: str, st: Settings, orders: list[dict], kind: str, solver: dict | None,
                 explanation: dict | None) -> dict:
    ev = evaluate(p, orders, st)
    floor = floor_cash(p, st)
    return {
        "key": key, "description": desc, "kind": kind, "settings": asdict(st), "feasible": ev["feasible"],
        "checks": ev["checks"], "metrics": ev["metrics"], "fill_by_sku": ev["fill_by_sku"], "solver": solver,
        "explanation": explanation, "orders": orders, "actions": actions(p, orders, ev),
        "series": {"cash": [round(x, 2) for x in ev["series"]["cash"]], "cash_floor": floor,
                   "inventory": {k: [round(x, 2) for x in v] for k, v in ev["series"]["inventory"].items()}},
    }


def inputs_summary(p: Problem, st: Settings) -> dict:
    return {
        "start": p.start.isoformat(), "end": (p.start + timedelta(days=p.horizon - 1)).isoformat(),
        "horizon_days": p.horizon, "cash": p.cash0, "min_cash": p.min_cash, "collect_lag_days": p.collect_lag,
        "known_flows_in": sum(v for v in p.flows.values() if v > 0),
        "known_flows_out": -sum(v for v in p.flows.values() if v < 0),
        "products": [{"sku": it.sku, "name": it.name, "supplier": it.supplier, "lead_days": it.lead,
                      "terms_days": it.terms, "unit_cost": it.cost, "price": it.price[-1],
                      "promo_price": min(it.price), "on_hand": it.on_hand,
                      "demand_per_day": round(it.mean_demand, 2),
                      "days_of_cover": round(it.on_hand / it.mean_demand, 1) if it.mean_demand else None,
                      "on_order": sum(q for _, q in it.pipeline), "sources": it.sources} for it in p.items],
        "suppliers": [{"code": s.code, "capacity_week": s.capacity_week, "sources": s.sources}
                      for s in p.suppliers.values()],
        "sources": p.sources,
    }


def stress(p: Problem, alt: dict, scenarios: list[str], *, runs: int, seed: int, replan: bool) -> dict:
    st = Settings(**alt["settings"])
    rows = simulate.stress(p, alt["orders"], st, scenarios, runs=runs, seed=seed, replan=replan)
    worst = min(rows, key=lambda r: r["as_planned"]["profit_p05"])
    return {
        "engine_version": ENGINE_VERSION, "alternative": alt["key"], "runs": runs, "seed": seed, "replan": replan,
        "label": "SIMULATED", "cash_floor": floor_cash(p, st), "scenarios": rows,
        "worst_case": {"scenario": worst["scenario"], "profit_p05": worst["as_planned"]["profit_p05"]},
        "method": "SimPy discrete-event replay; Poisson demand around the forecast; common random numbers across "
                  "the as-planned and replanned arms; percentiles over runs.",
    }

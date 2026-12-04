"""C4 CP-SAT plans satisfy every hard constraint, checked by the independent evaluator."""

import pytest

from app.services.planner import cpsat, engine
from app.services.planner.evaluate import evaluate, reorder_point_orders
from tests.planner_fixtures import item, problem, settings


def test_optimal_plan_passes_every_check_and_matches_evaluator():
    p = problem()
    st = settings()
    sol = cpsat.solve(p, st)
    assert sol.status == "OPTIMAL" and sol.orders
    ev = evaluate(p, sol.orders, st)
    assert ev["feasible"], ev["checks"]
    assert ev["metrics"]["objective"] == pytest.approx(sol.objective, abs=1.0)
    # 20 units on hand, 10/day: day 0-1 are covered, the earliest delivery is day 3, so day 2 is lost whatever is
    # ordered; everything after is served
    assert ev["lost_by_sku"]["A"] == 10 and ev["series"]["sales"]["A"][3:] == [10] * 18


def test_lead_time_precedence_and_horizon():
    p = problem([item(lead=5, H=21)], H=21)
    sol = cpsat.solve(p, settings())
    assert all(o["day"] + 5 <= 20 for o in sol.orders)
    ev = evaluate(p, sol.orders, settings())
    inv = ev["series"]["inventory"]["A"]
    # nothing can arrive before day 5: stock only falls until then
    assert all(inv[t] <= inv[t - 1] for t in range(1, 5))


def test_supplier_weekly_capacity_is_respected_and_binds():
    a, b = item("A", supplier="S1"), item("B", supplier="S1", demand=8)
    free = cpsat.solve(problem([a, b]), settings())
    capped = problem([item("A", supplier="S1"), item("B", supplier="S1", demand=8)], caps={"S1": 60})
    sol = cpsat.solve(capped, settings(service_level=0.5))
    week = {}
    for o in sol.orders:
        week[o["day"] // 7] = week.get(o["day"] // 7, 0) + o["qty"]
    assert max(week.values()) <= 60
    assert sum(o["qty"] for o in sol.orders) < sum(o["qty"] for o in free.orders)
    ev = evaluate(capped, sol.orders, settings(service_level=0.5))
    assert next(c for c in ev["checks"] if c["constraint"] == "supplier_capacity")["passed"]


def test_supplier_payment_falls_on_arrival_plus_terms():
    p = problem([item(lead=3, terms=7)], cash0=100_000, min_cash=0)
    orders = [{"sku": "A", "day": 0, "qty": 50}]
    ev = evaluate(p, orders, settings())
    cash = ev["series"]["cash"]
    sales = ev["series"]["sales"]["A"]
    collected = {t + 5: sales[t] * 100 for t in range(21)}
    for t in range(21):
        expected = 100_000 + sum(v for d, v in collected.items() if d <= t) - (3000 if t >= 10 else 0)
        assert cash[t] == pytest.approx(expected)


def test_budget_caps_spend():
    p = problem()
    sol = cpsat.solve(p, settings(budget=3000, service_level=0.5))
    spend = sum(o["qty"] * 60 for o in sol.orders)
    assert spend <= 3000
    assert next(c for c in evaluate(p, sol.orders, settings(budget=3000, service_level=0.5))["checks"]
                if c["constraint"] == "approved_budget")["passed"]


def test_same_inputs_same_plan():
    p = problem([item("A"), item("B", demand=7, lead=4, terms=10)])
    assert cpsat.solve(p, settings()).orders == cpsat.solve(p, settings()).orders


def test_optimize_returns_alternatives_actions_and_baseline():
    p = problem([item("A"), item("B", demand=6, on_hand=200)])
    r = engine.optimize(p, settings())
    keys = [a["key"] for a in r["alternatives"]]
    assert keys == ["balanced", "cash_conservative", "service_first", "reorder_point_baseline"]
    assert r["status"] == "FEASIBLE" and r["recommended"] == "balanced"
    bal = r["alternatives"][0]
    acts = bal["actions"]
    assert [a["seq"] for a in acts] == list(range(1, len(acts) + 1))
    po = [a for a in acts if a["action"] == "place_purchase_order"]
    pay = [a for a in acts if a["action"] == "pay_supplier"]
    assert len(po) == len(pay) == len(bal["orders"]) and po[0]["arrival_day"] == po[0]["day"] + 3
    assert any(a["action"] == "no_order" and a["sku"] == "B" for a in acts)
    assert r["alternatives"][3]["kind"] == "baseline" and r["alternatives"][3]["orders"] == reorder_point_orders(p)
    # the stored problem round-trips
    assert engine.problem_from_dict(engine.problem_to_dict(p)) == p

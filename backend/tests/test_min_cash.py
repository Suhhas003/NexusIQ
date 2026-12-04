"""C4 minimum cash: plans keep the reserve, trade service for liquidity when they must, and explain infeasibility."""

import pytest

from app.services.planner import cpsat, engine
from app.services.planner.evaluate import evaluate, reorder_point_orders
from tests.planner_fixtures import item, problem, settings


def _tight(**kw):
    # 30 days, demand 20/day at cost 60, 3,000 of headroom above the reserve. Orders arrive after 2 days and are
    # paid 8 days later; sales are collected after 15 days, so the first purchases fall due before any sale is
    # collected and only about two days' worth can be bought early.
    defaults = dict(H=30, cash0=53_000.0, min_cash=50_000.0, lag=15)
    defaults.update(kw)
    return problem([item("A", demand=20, on_hand=40, lead=2, terms=8, H=30)], **defaults)


def test_cash_never_below_minimum():
    p = _tight()
    st = settings(service_level=0.5)
    sol = cpsat.solve(p, st)
    assert sol.status in ("OPTIMAL", "FEASIBLE")
    ev = evaluate(p, sol.orders, st)
    assert min(ev["series"]["cash"]) >= 50_000 - 0.5 and ev["feasible"]


def test_tighter_reserve_buys_less_and_serves_less():
    loose = _tight(min_cash=0.0)
    tight = _tight()
    st = settings(service_level=0.5)
    a = evaluate(loose, cpsat.solve(loose, st).orders, st)["metrics"]
    b = evaluate(tight, cpsat.solve(tight, st).orders, st)["metrics"]
    assert b["purchase_spend"] < a["purchase_spend"]
    assert b["fill_rate"] < a["fill_rate"]
    assert b["lowest_cash"] >= 50_000 - 0.5


def test_rule_baseline_ignores_cash_and_breaches():
    p = _tight()
    ev = evaluate(p, reorder_point_orders(p), settings(service_level=0.5))
    assert not next(c for c in ev["checks"] if c["constraint"] == "minimum_cash")["passed"]


def test_service_target_that_cash_cannot_fund_is_infeasible_and_explained():
    p = _tight()
    st = settings(service_level=0.95)
    assert cpsat.solve(p, st).status == "INFEASIBLE"
    el = cpsat.solve(p, st, elastic=True)
    assert el.status == "OPTIMAL" and not el.cash_shortfall and el.service_shortfall  # service gives way, not cash
    exp = engine.explain(p, st, el)
    assert exp["reasons"][0]["constraint"] == "service_level" and "A can fill at most" in exp["reasons"][0]["message"]
    ev = evaluate(p, el.orders, st)
    assert next(c for c in ev["checks"] if c["constraint"] == "minimum_cash")["passed"]


def test_existing_payables_make_any_plan_infeasible():
    # a 30,000 payable on day 3 takes cash from 53,000 to 23,000 < 50,000 whatever is ordered
    p = _tight(flows={3: -30_000.0})
    r = engine.optimize(p, settings(service_level=0.5))
    assert r["status"] == "INFEASIBLE" and r["recommended"] is None
    reason = r["explanation"]["reasons"][0]
    assert reason["constraint"] == "minimum_cash" and reason["inherent"] is True
    assert reason["largest_payables"][0] == {"date": "2027-01-04", "amount": 30_000.0}
    assert any("payables" in s for s in r["explanation"]["suggestions"])
    bal = r["alternatives"][0]
    assert bal["kind"] == "least_violation" and not bal["feasible"]


def test_fallback_is_the_most_conservative_feasible_plan():
    p = problem([item("A", demand=12, on_hand=30, H=28)], H=28, cash0=200_000, min_cash=60_000, lag=10)
    r = engine.optimize(p, settings())
    alts = {a["key"]: a for a in r["alternatives"]}
    assert r["recommended"] == "balanced" and r["fallback"] == "cash_conservative"
    assert alts["cash_conservative"]["metrics"]["cash_floor"] == pytest.approx(72_000)
    assert alts["cash_conservative"]["metrics"]["lowest_cash"] >= alts["balanced"]["metrics"]["lowest_cash"]

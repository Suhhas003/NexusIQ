"""C4 stress test: SimPy disruptions and replanning from the realised state."""

from app.services.planner import cpsat, simulate
from tests.planner_fixtures import item, problem, settings


def _plan(**kw):
    p = problem([item("A", demand=15, on_hand=50, lead=4, terms=10, H=35),
                 item("B", demand=8, on_hand=30, lead=6, terms=15, cost=40, price=70, supplier="S2", H=35)],
                H=35, cash0=150_000, min_cash=40_000, lag=7, **kw)
    st = settings()
    return p, st, cpsat.solve(p, st).orders


def test_base_scenario_needs_no_replanning_and_arms_match():
    p, st, orders = _plan()
    r = simulate.stress(p, orders, st, ["base"], runs=3, seed=1)[0]
    a, b = r["as_planned"], r["replanned"]
    assert b["replans_mean"] == 0
    assert a["profit_mean"] == b["profit_mean"] and a["cash_p50"] == b["cash_p50"]  # common random numbers


def test_rejected_order_is_detected_and_replanned():
    p, st, orders = _plan()
    r = simulate.stress(p, orders, st, ["order_rejected"], runs=3, seed=2)[0]
    a, b = r["as_planned"], r["replanned"]
    assert b["runs_replanned"] == 3 and "order rejected" in b["example_replans"][0]["trigger"]
    assert b["lost_units_mean"] < a["lost_units_mean"] and b["fill_rate_mean"] > a["fill_rate_mean"]
    assert any("rejected" in e["event"] for e in a["example_events"])


def test_delay_that_no_new_order_can_beat_does_not_churn():
    # both orders go out on day 0; once their 7-day delay is known, no new order could arrive sooner, so the
    # projected shortfall is unavoidable and the replanner leaves the plan alone
    p, st, orders = _plan()
    assert {o["day"] for o in orders} == {0}
    base, delay = simulate.stress(p, orders, st, ["base", "supplier_delay"], runs=3, seed=3)
    assert delay["as_planned"]["fill_rate_mean"] < base["as_planned"]["fill_rate_mean"] - 0.1
    assert delay["replanned"]["replans_mean"] == 0
    assert delay["replanned"]["fill_rate_mean"] == delay["as_planned"]["fill_rate_mean"]


def test_short_delivery_and_demand_surge_are_replanned():
    p, st, orders = _plan()
    rows = {r["scenario"]: r for r in simulate.stress(p, orders, st, ["partial_delivery", "demand_surge"], runs=3,
                                                    seed=3)}
    short, surge = rows["partial_delivery"], rows["demand_surge"]
    assert "short delivery" in short["replanned"]["example_replans"][0]["trigger"]
    assert short["replanned"]["fill_rate_mean"] > short["as_planned"]["fill_rate_mean"] + 0.1
    assert short["replanned"]["profit_mean"] > short["as_planned"]["profit_mean"]
    assert "demand off forecast" in surge["replanned"]["example_replans"][0]["trigger"]
    assert surge["replanned"]["fill_rate_mean"] > surge["as_planned"]["fill_rate_mean"]


def test_late_collection_lowers_cash_and_can_breach():
    p, st, orders = _plan(flows={2: 20_000.0, 5: 15_000.0})
    base, late = simulate.stress(p, orders, st, ["base", "late_collection"], runs=2, seed=4, replan=False)
    assert late["as_planned"]["lowest_cash_worst"] < base["as_planned"]["lowest_cash_worst"]
    assert late["replanned"] is None


def test_partial_delivery_and_demand_surge_reduce_fill():
    p, st, orders = _plan()
    rows = {r["scenario"]: r for r in simulate.stress(p, orders, st, ["base", "partial_delivery", "demand_surge"],
                                                    runs=2, seed=5, replan=False)}
    for k in ("partial_delivery", "demand_surge"):
        assert rows[k]["as_planned"]["fill_rate_mean"] < rows["base"]["as_planned"]["fill_rate_mean"]


def test_stress_is_reproducible_by_seed():
    p, st, orders = _plan()
    one = simulate.stress(p, orders, st, ["random_mix"], runs=2, seed=9)
    two = simulate.stress(p, orders, st, ["random_mix"], runs=2, seed=9)
    assert one == two

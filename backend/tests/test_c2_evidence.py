"""C2 controlled scenarios: each of the four recommended actions, gate behaviour, and VOI properties.

Contexts are built directly (no database), so each scenario changes exactly one piece of evidence relative to a
fully evidenced baseline.
"""

from datetime import date, timedelta

import pytest

from app.services.c2.context import EvidenceContext, Fact, Flow, Source
from app.services.c2.engine import content_hash, evaluate

AS_OF = date(2026, 12, 1)
SNAP = date(2026, 11, 30)
DECL = Source("declared", "test master data")


def demand_series(days: int = 56) -> list[float]:
    # deterministic pattern averaging 10 units/day
    pattern = [6, 14, 9, 11, 8, 12, 10]
    return [float(pattern[i % 7]) for i in range(days)]


def make_ctx(**over) -> EvidenceContext:
    ctx = EvidenceContext(
        decision_type="inventory_replenishment", sku="SKU-X", as_of=AS_OF, data_fingerprint="f" * 64,
        reconciliation_run_id="run-1", reconciliation_stale=False, product_exists=True,
        unit_cost=Fact(100.0, DECL), unit_price=Fact(150.0, DECL), purchase_cost=Fact(100.0, DECL),
        daily_demand=demand_series(), history_weeks=12.0, on_hand=Fact(80.0, DECL, SNAP),
        supplier_code=Fact("SUP-X", DECL), lead_time_declared=Fact(7.0, DECL), terms_declared=Fact(30.0, DECL),
        capacity=Fact(1000.0, DECL), cash=Fact(500_000.0, DECL, SNAP), min_cash=Fact(100_000.0, DECL, SNAP),
        invoices_loaded=True, flows=[Flow(AS_OF + timedelta(days=10), -20_000.0, "AP-1")],
        data_end=SNAP, demand_window_end=AS_OF,
    )
    for k, v in over.items():
        setattr(ctx, k, v)
    return ctx


def items_by_key(content: dict) -> dict:
    return {i["key"]: i for i in content["items"]}


def test_fully_evidenced_request_proceeds_with_an_order():
    c = evaluate(make_ctx())
    assert c["readiness_status"] == "READY" and c["recommended_action"] == "PROCEED"
    assert all(i["status"] == "PASS" for i in c["items"])
    best = c["model"]["alternatives"][0]
    # 80 units cover 8 days; demand over the 42-day horizon is ~420, so ordering is clearly worth it
    assert best["order_qty"] > 200
    assert best["cash_breach_prob"] == 0
    assert c["model"]["voi"] == []  # nothing uncertain that could be acquired


def test_observed_lead_time_is_conditional_and_low_voi_gives_conservative_alternatives():
    c = evaluate(make_ctx(lead_time_declared=None, lead_time_observed=[6.0, 7.0, 7.0, 8.0],
                          lead_time_observed_source=Source("derived", "receipts")))
    it = items_by_key(c)["lead_time"]
    assert it["status"] == "WARN" and it["basis"] == "observed" and it["value"] == 7.0
    assert c["readiness_status"] == "CONDITIONAL"
    assert c["recommended_action"] == "CONSERVATIVE_ALTERNATIVES"
    lt = next(r for r in c["model"]["voi"] if r["key"] == "lead_time")
    assert 0 <= lt["voi"] < 500  # a tight observed range is not worth a call to the supplier


def test_missing_lead_time_without_observations_requests_it_with_a_voi_estimate():
    c = evaluate(make_ctx(lead_time_declared=None, lead_time_observed=[9.0]))
    assert items_by_key(c)["lead_time"]["status"] == "FAIL"
    assert c["readiness_status"] == "INSUFFICIENT"
    assert c["recommended_action"] == "REQUEST_INFORMATION"
    req = c["requests"][0]
    assert req["key"] == "lead_time" and req["required"] is True
    assert req["voi"] is not None and req["voi"] > 0  # broad prior: knowing it changes the order


def test_disputed_stock_on_a_cheap_item_is_not_worth_a_recount():
    # 50 margin per unit: over-ordering only costs holding, so a 500 recount is not worth it
    c = evaluate(make_ctx(on_hand=Fact(400.0, DECL, SNAP),
                          on_hand_alternative=Fact(0.0, Source("derived", "roll-forward"), SNAP)))
    assert c["readiness_status"] == "CONDITIONAL"
    assert c["recommended_action"] == "CONSERVATIVE_ALTERNATIVES"
    row = c["model"]["voi"][0]
    assert row["key"] == "on_hand" and 0 < row["voi"] < 500


def test_disputed_stock_on_a_high_value_item_requests_a_recount():
    hi = Fact(1000.0, DECL)
    c = evaluate(make_ctx(unit_cost=hi, purchase_cost=hi, unit_price=Fact(1500.0, DECL),
                          on_hand=Fact(400.0, DECL, SNAP),
                          on_hand_alternative=Fact(0.0, Source("derived", "roll-forward"), SNAP)))
    assert items_by_key(c)["on_hand"]["basis"] == "disputed"
    assert c["readiness_status"] == "CONDITIONAL"
    assert c["recommended_action"] == "REQUEST_INFORMATION"
    top = c["requests"][0]
    assert top["key"] == "on_hand" and top["net_voi"] > 500
    row = next(r for r in c["model"]["voi"] if r["key"] == "on_hand")
    assert row["decision_varies"] is True  # the best order differs between 0 and 400 units on hand


def test_too_little_history_abstains_because_history_cannot_be_requested():
    c = evaluate(make_ctx(history_weeks=2.0, daily_demand=demand_series(14)))
    assert items_by_key(c)["demand_history"]["status"] == "FAIL"
    assert c["readiness_status"] == "INSUFFICIENT"
    assert c["recommended_action"] == "ABSTAIN"
    assert any("cannot be fixed by asking" in r for r in c["reasons"])


def test_missing_evidence_that_arrives_after_the_deadline_abstains():
    c = evaluate(make_ctx(lead_time_declared=None), deadline_days=1)  # lead time takes 2 days to obtain
    assert c["readiness_status"] == "INSUFFICIENT" and c["recommended_action"] == "ABSTAIN"


def test_supplied_evidence_moves_the_request_to_proceed():
    before = evaluate(make_ctx(lead_time_declared=None))
    sub = {"lead_time_days": Fact(7.0, Source("submitted", "Supplier confirmed by phone"), AS_OF)}
    after = evaluate(make_ctx(lead_time_declared=None, submitted=sub))
    assert before["recommended_action"] == "REQUEST_INFORMATION"
    assert after["readiness_status"] == "READY" and after["recommended_action"] == "PROCEED"
    assert items_by_key(after)["lead_time"]["sources"][0]["kind"] == "submitted"


@pytest.mark.parametrize("age,status", [(3, "PASS"), (12, "WARN"), (45, "FAIL")])
def test_stock_freshness_gate(age, status):
    snap = AS_OF - timedelta(days=age)
    c = evaluate(make_ctx(on_hand=Fact(80.0, DECL, snap), data_end=snap))
    assert items_by_key(c)["on_hand"]["status"] == status


def test_stale_reconciliation_blocks_and_asks_to_reconcile():
    c = evaluate(make_ctx(reconciliation_stale=True))
    assert c["readiness_status"] == "INSUFFICIENT" and c["recommended_action"] == "REQUEST_INFORMATION"
    assert c["requests"][0]["key"] == "reconciliation"


def test_missing_minimum_cash_reserve_is_a_hard_gate_not_a_score():
    c = evaluate(make_ctx(min_cash=None))
    assert sum(1 for i in c["items"] if i["status"] != "PASS") == 1  # everything else passes...
    assert c["readiness_status"] == "INSUFFICIENT"  # ...but one hard gate is enough to block
    assert c["model"]["model_ran"] is False


def test_tight_cash_keeps_the_order_inside_the_reserve():
    # 30,000 above the reserve, minus a 20,000 payable: an order beyond ~100 units would breach it when paid
    c = evaluate(make_ctx(cash=Fact(130_000.0, DECL, SNAP), terms_declared=Fact(0.0, DECL)))
    best = c["model"]["alternatives"][0]
    assert best["order_value"] <= 10_000 + 1e-6
    loose = evaluate(make_ctx(terms_declared=Fact(0.0, DECL)))["model"]["alternatives"][0]
    assert loose["order_qty"] > best["order_qty"]


def test_voi_is_non_negative_deterministic_and_zero_for_known_inputs():
    ctx = make_ctx(lead_time_declared=None, terms_declared=None, lead_time_observed=[3.0, 9.0, 15.0, 21.0],
                   terms_observed=[0.0, 30.0, 60.0])
    a, b = evaluate(ctx), evaluate(ctx)
    assert content_hash(a) == content_hash(b)
    assert {r["key"] for r in a["model"]["voi"]} == {"lead_time", "payment_terms"}
    assert all(r["voi"] >= 0 for r in a["model"]["voi"])
    assert a["model"]["joint_voi"]["voi"] >= max(r["voi"] for r in a["model"]["voi"]) - 50  # MC tolerance


def test_promotion_readiness_needs_discounted_and_regular_weeks():
    base = dict(decision_type="promotion_evaluation", substitute_sku=Fact("SKU-Y", DECL),
                complement_sku=Fact("SKU-Z", DECL))
    ok = evaluate(make_ctx(promo_weeks=4, non_promo_weeks=8, **base))
    assert ok["readiness_status"] == "READY" and ok["model"] is None
    none = evaluate(make_ctx(promo_weeks=0, non_promo_weeks=12, **base))
    assert none["readiness_status"] == "INSUFFICIENT" and none["recommended_action"] == "ABSTAIN"

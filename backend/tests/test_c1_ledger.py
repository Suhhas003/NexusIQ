"""C1 unit tests: posting rules, ledger invariants, roll-forwards, matching, process mining, graph.

These run the pure C1 functions on small hand-built records so each rule is checked in isolation.
"""

from datetime import UTC, date, datetime
from decimal import Decimal as D
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import pytest

from app.services.c1 import graph, ledger, process, reconcile
from app.services.c1.state import State

TZ = ZoneInfo("Asia/Kolkata")


def ts(d: str, h: int = 10) -> datetime:
    y, m, dd = map(int, d.split("-"))
    return datetime(y, m, dd, h, tzinfo=TZ).astimezone(UTC)


def rec(**kw):
    kw.setdefault("is_synthetic", False)
    return NS(**kw)


def base_state() -> State:
    """One supplier, one customer, two SKUs; a clean P2P and O2C cycle between two snapshots."""
    s = State(org_id="o", currency="INR", tz=TZ)
    s.suppliers = [rec(code="S1", name="Supplier", lead_time_days=5, payment_terms_days=30, capacity_per_week=None)]
    s.customers = [rec(code="C1", name="Customer", segment="retail", payment_terms_days=15)]
    s.products = [rec(sku="A", name="A", unit_cost=D("10"), unit_price=D("15"), substitute_sku="B", complement_sku=None),
                  rec(sku="B", name="B", unit_cost=D("20"), unit_price=D("30"), substitute_sku=None, complement_sku=None)]
    s.purchase_orders = [rec(po_number="PO1", supplier_code="S1", order_date=date(2026, 9, 1),
                             promised_date=date(2026, 9, 6))]
    s.po_lines = [rec(po_number="PO1", sku="A", ordered_qty=D("100"), unit_cost=D("10"))]
    s.receipts = [rec(receipt_number="G1", po_number="PO1", sku="A", received_qty=D("100"),
                      received_at=ts("2026-09-05"), warehouse="MAIN")]
    s.sales_orders = [rec(so_number="SO1", customer_code="C1", order_date=date(2026, 9, 10), promised_date=None)]
    s.so_lines = [rec(so_number="SO1", sku="A", quantity=D("40"), unit_price=D("15"), discount_pct=D("0.1"))]
    s.fulfilments = [rec(shipment_number="SH1", so_number="SO1", sku="A", fulfilled_qty=D("40"),
                         shipped_at=ts("2026-09-11"), warehouse="MAIN")]
    s.invoices = [
        rec(invoice_number="AP1", invoice_type="AP", counterparty_code="S1", reference_number="PO1",
            invoice_date=date(2026, 9, 5), due_date=date(2026, 10, 5), amount=D("1000")),
        rec(invoice_number="AR1", invoice_type="AR", counterparty_code="C1", reference_number="SO1",
            invoice_date=date(2026, 9, 11), due_date=date(2026, 9, 26), amount=D("540")),  # 40 x 15 x 0.9
    ]
    s.payments = [rec(payment_number="P1", invoice_number="AR1", payment_date=date(2026, 9, 20), amount=D("540"),
                      direction="IN")]
    s.inventory = [rec(sku="A", warehouse="MAIN", on_hand_qty=D("10"), as_of=date(2026, 9, 1)),
                   rec(sku="B", warehouse="MAIN", on_hand_qty=D("5"), as_of=date(2026, 9, 1)),
                   rec(sku="A", warehouse="MAIN", on_hand_qty=D("70"), as_of=date(2026, 10, 1)),
                   rec(sku="B", warehouse="MAIN", on_hand_qty=D("5"), as_of=date(2026, 10, 1))]
    s.cash = [rec(as_of=date(2026, 9, 1), amount=D("5000"), min_cash_reserve=D("1000")),
              rec(as_of=date(2026, 10, 1), amount=D("5540"), min_cash_reserve=D("1000"))]
    return s


def run_all(s: State):
    p = ledger.determine_period(s)
    entries, findings = ledger.post(s, p)
    return p, entries, findings


def test_every_entry_balances_and_trial_balance_balances():
    p, entries, findings = run_all(base_state())
    assert findings == []
    assert all(e.balanced for e in entries)
    tb = ledger.trial_balance(entries)
    assert tb["balanced"] and tb["total_debit"] == tb["total_credit"]
    assert reconcile.check_ledger(entries) == []
    assert [e.rule for e in entries] == ["OPEN_CASH", "OPEN_INV", "OPEN_INV", "GR", "AP_INV", "SHIP", "AR_INV",
                                         "AR_PAY"]


def test_ledger_balances_equal_rolled_forward_positions():
    s = base_state()
    p, entries, _ = run_all(s)
    b = ledger.balances(entries)
    assert b["1000"] == D("5540")                       # opening cash + collection
    assert b["1200"] == D("70") * 10 + D("5") * 20       # closing stock at standard cost
    assert b["1100"] == 0 and b["2000"] == D("1000") and b["2100"] == 0
    assert b["4000"] == D("540") and b["5000"] == D("400")
    k = reconcile.kpis(entries, p)
    assert k["gross_profit"] == "140.00" and k["gross_margin_pct"] == "25.93"


def test_purchase_price_variance_and_unknown_sku():
    s = base_state()
    s.po_lines[0].unit_cost = D("11")  # PO price above standard cost 10
    s.receipts.append(rec(receipt_number="G2", po_number="PO1", sku="ZZZ", received_qty=D("1"),
                          received_at=ts("2026-09-06"), warehouse="MAIN"))
    p, entries, findings = run_all(s)
    gr = next(e for e in entries if e.source_key == "G1/A")
    assert {(ln.account, ln.debit, ln.credit) for ln in gr.lines} == {
        ("1200", D("1000.00"), D("0")), ("5100", D("100.00"), D("0")), ("2100", D("0"), D("1100.00"))}
    assert gr.balanced
    assert [(f.code, f.object_key) for f in findings] == [("unvalued_movement", "G2/ZZZ")]


def test_unapplied_payments_post_to_suspense_accounts():
    s = base_state()
    s.payments += [rec(payment_number="P2", invoice_number="NOPE", payment_date=date(2026, 9, 21), amount=D("50"),
                       direction="IN"),
                   rec(payment_number="P3", invoice_number="NOPE2", payment_date=date(2026, 9, 21), amount=D("30"),
                       direction="OUT")]
    p, entries, _ = run_all(s)
    b = ledger.balances(entries)
    assert b["2200"] == D("50") and b["1300"] == D("30")
    _, f = reconcile.payments_check(s, p)
    assert sorted(x.object_key for x in f if x.code == "unapplied_payment") == ["P2", "P3"]


def test_events_outside_the_period_are_not_posted():
    s = base_state()
    s.invoices.append(rec(invoice_number="AR0", invoice_type="AR", counterparty_code="C1", reference_number="SO1",
                          invoice_date=date(2026, 8, 30), due_date=date(2026, 9, 14), amount=D("5")))
    p, entries, findings = run_all(s)
    assert "AR0" not in {e.source_key for e in entries}
    assert [(f.code, f.object_key) for f in findings] == [("before_period", "AR0")]


def test_inventory_rollforward_detects_unexplained_difference():
    s = base_state()
    p = ledger.determine_period(s)
    rows, f = reconcile.inventory_rollforward(s, p)
    assert f == [] and all(r["ok"] for r in rows)
    s.inventory[2].on_hand_qty = D("65")  # 5 units missing at the closing count
    rows, f = reconcile.inventory_rollforward(s, p)
    assert [(x.code, x.object_key, x.quantity, x.amount) for x in f] == [
        ("inventory_mismatch", "A@MAIN", D("-5"), D("-50.00"))]


def test_cash_rollforward_and_minimum_reserve():
    s = base_state()
    p = ledger.determine_period(s)
    rows, series, f = reconcile.cash_rollforward(s, p)
    assert f == [] and rows[0]["ok"] and series[-1]["closing"] == "5540.00" and len(series) == 30
    s.cash[1].amount = D("5500")
    s.payments.append(rec(payment_number="P9", invoice_number="AP1", payment_date=date(2026, 9, 25),
                          amount=D("4600"), direction="OUT"))
    _, _, f = reconcile.cash_rollforward(s, p)
    assert {x.code for x in f} == {"cash_mismatch", "below_min_cash"}


def test_three_way_match():
    s = base_state()
    p = ledger.determine_period(s)
    rows, f = reconcile.three_way_match(s, p)
    assert rows[0]["status"] == "matched" and [x.severity for x in f] == []
    s.invoices[0].amount = D("1060")  # 6 % above received value
    s.receipts.append(rec(receipt_number="G9", po_number="PO404", sku="A", received_qty=D("3"),
                          received_at=ts("2026-09-07"), warehouse="MAIN"))
    rows, f = reconcile.three_way_match(s, p)
    codes = {(x.code, x.object_key): x for x in f}
    assert codes[("price_variance", "PO1")].amount == D("60.00")
    assert ("receipt_without_po", "G9/A") in codes
    s.receipts.append(rec(receipt_number="G10", po_number="PO1", sku="A", received_qty=D("5"),
                          received_at=ts("2026-09-08"), warehouse="MAIN"))
    _, f = reconcile.three_way_match(s, p)
    assert any(x.code == "over_receipt" for x in f)


def test_order_to_cash_uses_discount_fraction_and_flags_variances():
    s = base_state()
    p = ledger.determine_period(s)
    _, f = reconcile.order_to_cash(s, p)
    assert f == []  # 40 x 15 x (1 - 0.1) = 540 invoiced: no false positive
    s.invoices[1].amount = D("600")
    _, f = reconcile.order_to_cash(s, p)
    assert [(x.code, x.amount) for x in f] == [("billing_variance", D("60.00"))]


def test_overdue_and_overpayment():
    s = base_state()
    p = ledger.determine_period(s)
    aging, f = reconcile.payments_check(s, p)
    # AP1 (1000, due 2026-10-05) is open but not yet due at the period end 2026-10-01
    assert aging["AP"]["open_count"] == 1 and aging["AP"]["buckets"]["current"] == "1000.00"
    assert [x.code for x in f] == []
    s.payments.append(rec(payment_number="P2", invoice_number="AR1", payment_date=date(2026, 9, 22),
                          amount=D("10"), direction="IN"))
    s.invoices[0].due_date = date(2026, 9, 20)
    _, f = reconcile.payments_check(s, p)
    assert {(x.code, x.object_key) for x in f} == {("overpayment", "AR1"), ("overdue_payable", "S1")}


def _event(case, activity, t, process_name):
    return rec(event_id=f"{activity}:{case}", case_id=case, activity=activity, timestamp=ts(t[:10], int(t[11:13])),
               process=process_name)


def test_process_mining_variants_and_precedence_violations():
    s = base_state()
    s.events = [
        _event("PO1", "Create Purchase Order", "2026-09-01T09", "P2P"),
        _event("PO1", "Record Goods Receipt", "2026-09-05T10", "P2P"),
        _event("PO1", "Receive Supplier Invoice", "2026-09-05T16", "P2P"),
        _event("PO1", "Pay Supplier Invoice", "2026-10-05T12", "P2P"),
        _event("SO1", "Ship Goods", "2026-09-10T09", "O2C"),          # shipped before the order was created
        _event("SO1", "Create Sales Order", "2026-09-10T11", "O2C"),
        _event("SO1", "Issue Sales Invoice", "2026-09-11T18", "O2C"),
    ]
    out, f = process.mine(s)
    p2p, o2c = out["processes"]["P2P"], out["processes"]["O2C"]
    assert p2p["cases"] == 1 and p2p["completed_cases"] == 1 and p2p["case_duration_days"]["count"] == 1
    assert "discovery_error" not in p2p, p2p.get("discovery_error")
    assert p2p["variants"] == [{"activities": process.REFERENCE["P2P"], "cases": 1}]
    assert {(e["from"], e["to"]) for e in p2p["dfg"]} == {
        ("Create Purchase Order", "Record Goods Receipt"), ("Record Goods Receipt", "Receive Supplier Invoice"),
        ("Receive Supplier Invoice", "Pay Supplier Invoice")}
    assert [(x.code, x.object_key, x.details["later"]) for x in f] == [
        ("precedence_violation", "SO1", "Ship Goods")]
    assert o2c["conformance"]["cases_with_violations"] == 1


def test_supplier_performance_observes_lead_time_even_when_undeclared():
    s = base_state()
    s.suppliers[0].lead_time_days = None
    perf = process.supplier_performance(s)[0]
    assert perf["declared_lead_time_days"] is None
    assert perf["observed_lead_time_days"]["median"] == 4.0 and perf["on_time_pct"] == 100.0


def test_graph_typed_edges_impact_and_missing_nodes():
    s = base_state()
    s.receipts.append(rec(receipt_number="G9", po_number="PO404", sku="A", received_qty=D("3"),
                          received_at=ts("2026-09-07"), warehouse="MAIN"))
    g = graph.build_graph(s)
    summ = graph.summary(g)
    assert "purchase_order:PO404" in summ["missing_nodes"]
    assert {"supplies", "orders", "received", "stocks", "consumed", "places", "fulfilled", "invoiced", "paid",
            "posted_to", "depends_on"} <= set(summ["edge_types"])
    imp = graph.impact(g, "supplier:S1", 4)
    assert imp["affected_products"] == ["A", "B"]  # A directly, B via the substitute relation
    assert imp["exposure"]["open_payables"] == "1000.00"
    assert imp["paths"]["fulfilment:SH1"] == ["supplies", "orders", "consumed"]
    nb = graph.neighborhood(g, "product:A", depth=1, limit=10)
    assert nb["nodes"][0]["id"] == "product:A" and len(nb["nodes"]) <= 10
    with pytest.raises(KeyError):
        graph.impact(g, "supplier:NOPE")

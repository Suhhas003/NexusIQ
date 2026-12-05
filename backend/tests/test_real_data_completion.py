"""Filling the gaps of a real retail dataset (adapters.complete) and loading it like a user upload.

A tiny converted dataset in the adapters' output format is completed; the result must:
* keep the real sales unchanged and flagged real, and flag every reconstructed file synthetic;
* reconcile exactly in C1 (stock and cash roll-forwards, three-way and order-to-cash matching, conformance);
* be plannable end to end, with the currency's default order cost.
"""

import json
import uuid
from datetime import date, timedelta

import pandas as pd

from app.models import Organization
from app.services.adapters.complete import Assumptions, complete
from app.services.adapters.load import load_dir
from app.services.c1 import process
from app.services.planner.problem import default_order_cost
from tests.conftest import org_headers, register_and_login

START = date(2024, 1, 1)


def _toy(src):
    src.mkdir()
    (src / "manifest.json").write_text(json.dumps({
        "dataset": "toy", "title": "Toy shop (test)", "licence": "test", "organization_currency": "GBP",
        "organization_timezone": "Europe/London", "upload_order": []}), encoding="utf-8")
    pd.DataFrame([["A1", "RED BAG LARGE", "", "6.00", "10.00", "unit"],
                  ["A2", "RED BAG SMALL", "", "3.00", "5.00", "unit"],
                  ["B1", "TEA CUP", "", "1.40", "2.00", "unit"]],
                 columns=["sku", "name", "category", "unit_cost", "unit_price", "uom"]).to_csv(
        src / "toy_products.csv", index=False)
    pd.DataFrame([["C1", "Customer 1", "", "UK", ""], ["GUEST", "Guest customers", "", "", ""]],
                 columns=["customer_code", "name", "segment", "region", "payment_terms_days"]).to_csv(
        src / "toy_customers.csv", index=False)
    rows, n = [], 0
    for t in range(90):
        d = (START + timedelta(days=t)).isoformat()
        for cust in ("C1", "GUEST"):
            n += 1
            for sku, q in (("A1", 3 + t % 4), ("A2", 2 + (t * 7) % 5), ("B1", 40 if t == 50 else 1 + t % 2)):
                rows.append([f"SO{n}", cust, sku, str(q), "10.00" if sku == "A1" else "5.00" if sku == "A2" else
                             "2.00", "", d, "", "GBP"])
    pd.DataFrame(rows, columns=["so_number", "customer_code", "sku", "quantity", "unit_price", "discount_pct",
                                "order_date", "promised_date", "currency"]).to_csv(src / "toy_sales_orders.csv",
                                                                                   index=False)


def test_complete_and_reconcile(client, db_session_factory, tmp_path):
    src, out = tmp_path / "toy", tmp_path / "toy_completed"
    _toy(src)
    m = complete(src, out, start=START, end=START + timedelta(days=90), top=3, a=Assumptions(n_suppliers=2))

    kinds = {f["kind"]: f["synthetic"] for f in m["upload_order"]}
    assert kinds["sales_orders"] is False and kinds["products"] is False and kinds["customers"] is False
    assert all(kinds[k] for k in ("suppliers", "purchase_orders", "goods_receipts", "fulfilments", "invoices",
                                  "payments", "inventory_snapshot", "cash_balance", "event_log"))
    real = pd.read_csv(src / "toy_sales_orders.csv", dtype=str, keep_default_na=False)
    done = pd.read_csv(out / "toy_sales_orders.csv", dtype=str, keep_default_na=False)
    assert len(done) == len(real) and set(done["so_number"]) == set(real["so_number"])  # real sales kept as is
    assert m["derived_links"]["substitute"] == {"A1": "A2", "A2": "A1"}  # same name family
    assert m["reconstruction"]["expedited_lines"] >= 1  # the 40-unit spike on day 50 needed an expedite

    owner = register_and_login(client)
    r = client.post("/api/v1/organizations", json={"name": "Toy (real + reconstructed)", "base_currency": "GBP",
                                                   "timezone": "Europe/London"}, headers=owner["headers"])
    oid = r.json()["id"]
    h = org_headers(owner, oid)
    with db_session_factory() as db:
        org = db.get(Organization, uuid.UUID(oid))
        res = load_dir(db, org, None, out)
    assert all(x["rejected"] == 0 for x in res)

    j = client.post("/api/v1/reconciliation/runs", headers=h).json()
    run = client.get(f"/api/v1/jobs/{j['id']}", headers=h).json()["result"]
    assert run["balanced"] and run["exceptions"]["error"] == 0 and run["exceptions"]["warning"] == 0, run

    j = client.post("/api/v1/plans/optimize", headers=h, json={"horizon_days": 28})
    plan = client.get(f"/api/v1/jobs/{j.json()['id']}", headers=h).json()
    assert plan["status"] == "succeeded", plan
    p = client.get(f"/api/v1/plans/{plan['result']['plan_id']}", headers=h).json()
    assert p["is_synthetic"]  # reconstructed inputs keep the synthetic flag on the plan

    # ... but the organization is named for what it is: real sales, rebuilt finance
    me = client.get("/api/v1/auth/me", headers=owner["headers"]).json()
    mix = next(m for m in me["memberships"] if m["organization_id"] == oid)["data_mix"]
    assert mix["label"] == "real_sales_rebuilt_finance" and mix["text"] == "Real sales + rebuilt finance"
    assert mix["real_kinds"] == ["customers", "products", "sales_orders"] and "payments" in mix["synthetic_kinds"]
    rep = client.get("/api/v1/reports/inventory_position?format=json", headers=h).json()
    assert rep["meta"]["data_label"] == "REAL_SALES_REBUILT_FINANCE"
    st = next(a for a in p["result"]["alternatives"] if a["key"] == "balanced")["settings"]
    assert st["order_cost"] == default_order_cost("GBP") == 10.0


def test_data_mix_classification():
    from app.services.datamix import classify

    assert classify(set(), set()) == "empty"
    assert classify({"sales_orders", "products"}, set()) == "real"
    assert classify(set(), {"sales_orders", "payments"}) == "synthetic"
    assert classify({"sales_orders", "products", "customers"}, {"payments", "invoices"}) == "real_sales_rebuilt_finance"
    assert classify({"sales_orders", "payments"}, {"invoices"}) == "mixed"  # real finance too: not "rebuilt"
    assert classify({"products"}, {"sales_orders", "payments"}) == "mixed"  # sales not real


def _p2p(case_id, policy, steps):
    from datetime import UTC, datetime
    from types import SimpleNamespace as NS

    t = datetime(2018, 1, 1, tzinfo=UTC)
    return [NS(case_id=case_id, activity=a, timestamp=t + timedelta(days=i), event_id=f"{case_id}:{i}",
               process="P2P", matching_policy=policy) for i, a in enumerate(steps)]


def test_p2p_conformance_follows_each_case_matching_policy():
    po, gr, inv, pay = "Create Purchase Order Item", "Record Goods Receipt", "Record Invoice Receipt", "Clear Invoice"
    ev = (_p2p("after_ok", "THREE_WAY_AFTER_GR", [po, gr, inv, pay])
          + _p2p("after_bad", "THREE_WAY_AFTER_GR", [po, inv, gr, pay])     # invoice before GR: not allowed
          + _p2p("before_ok", "THREE_WAY_BEFORE_GR", [po, inv, gr, pay])   # invoice first is allowed
          + _p2p("before_bad", "THREE_WAY_BEFORE_GR", [po, inv, pay, gr])  # paid before the goods arrived
          + _p2p("two_way_ok", "TWO_WAY", [po, inv, pay])                  # no goods receipt expected
          + _p2p("consignment_ok", "CONSIGNMENT", [po, gr])
          + _p2p("no_policy", None, [po, inv, gr, pay]))                   # reference process, as before
    from types import SimpleNamespace as NS
    mined, findings = process.mine(NS(events=ev))
    flagged = {(f.object_key, f.details["earlier"], f.details["later"]) for f in findings}
    assert flagged == {("after_bad", "Record Goods Receipt", "Receive Supplier Invoice"),
                       ("before_bad", "Record Goods Receipt", "Pay Supplier Invoice"),
                       ("no_policy", "Record Goods Receipt", "Receive Supplier Invoice")}
    conf = mined["processes"]["P2P"]["conformance"]
    assert conf["cases_with_violations"] == 3
    assert conf["policies"] == {"THREE_WAY_AFTER_GR": 2, "THREE_WAY_BEFORE_GR": 2, "TWO_WAY": 1, "CONSIGNMENT": 1,
                                "REFERENCE": 1}


def test_erp_activity_names_are_recognised():
    from datetime import UTC, datetime
    from types import SimpleNamespace as NS

    t = datetime(2018, 1, 1, tzinfo=UTC)
    ev = [NS(case_id="c1", activity=a, timestamp=t + timedelta(hours=i), event_id=f"e{i}", process="P2P")
          for i, a in enumerate(["Create Purchase Order Item", "Record Invoice Receipt", "Record Goods Receipt",
                                 "Clear Invoice"])]
    mined, findings = process.mine(NS(events=ev))
    assert mined["processes"]["P2P"]["completed_cases"] == 1
    assert [(f.details["earlier"], f.details["later"]) for f in findings] == [
        ("Record Goods Receipt", "Receive Supplier Invoice")]

"""C2 through the API on the synthetic ABC Retail demo: readiness per SKU reflects the data's known gaps, a request
can be evaluated, supplied with missing evidence and re-evaluated, and every evaluation is an immutable hashed
snapshot."""

import pytest

from tests.conftest import create_org, org_headers, register_and_login


def _job(client, h, r):
    assert r.status_code == 202, r.text
    return client.get(f"/api/v1/jobs/{r.json()['id']}", headers=h).json()


@pytest.fixture()
def demo(client):
    u = register_and_login(client)
    org = create_org(client, u)
    h = org_headers(u, org)
    assert _job(client, h, client.post("/api/v1/demo/abc-retail", headers=h))["status"] == "succeeded"
    assert _job(client, h, client.post("/api/v1/reconciliation/runs", headers=h))["status"] == "succeeded"
    return {"u": u, "org": org, "h": h}


def _items(content):
    return {i["key"]: i for i in content["items"]}


def test_readiness_reflects_the_demo_data(client, demo):
    h = demo["h"]
    types = client.get("/api/v1/decision-readiness/types", headers=h).json()
    assert {t["key"] for t in types} == {"inventory_replenishment", "promotion_evaluation"}

    a = client.get("/api/v1/decision-readiness/inventory_replenishment?sku=SKU-A", headers=h).json()
    assert a["as_of"] == "2026-11-30"  # defaults to the latest snapshot date of the data
    assert a["readiness_status"] == "READY" and a["recommended_action"] == "PROCEED"
    assert a["label"] == "SYNTHETIC" and a["estimate_kind"] == "PREDICTIVE_SIMULATION"
    assert _items(a)["lead_time"]["display"] == "7 days"  # SUP-01 declares 7 days

    # SUP-03 never declared lead time or terms: they are derived from receipts and invoices -> conditional
    c = client.get("/api/v1/decision-readiness/inventory_replenishment?sku=SKU-C", headers=h).json()
    lt = _items(c)["lead_time"]
    assert c["readiness_status"] == "CONDITIONAL"
    assert lt["status"] == "WARN" and lt["basis"] == "observed" and lt["sources"][0]["kind"] == "derived"
    assert c["recommended_action"] in {"CONSERVATIVE_ALTERNATIVES", "REQUEST_INFORMATION"}

    # SKU-D's stock count is disputed by reconciliation (the 40 units of the unmatched receipt)
    d = client.get("/api/v1/decision-readiness/inventory_replenishment?sku=SKU-D", headers=h).json()
    oh = _items(d)["on_hand"]
    assert oh["status"] == "WARN" and oh["basis"] == "disputed"
    assert d["model"]["inputs"]["on_hand"]["max"] - d["model"]["inputs"]["on_hand"]["min"] == 40

    voi = client.post("/api/v1/information/voi", headers=h, json={"sku": "SKU-D"}).json()
    assert voi["model"]["voi"][0]["key"] == "on_hand" and voi["model"]["voi"][0]["voi"] >= 0

    promo = client.get("/api/v1/decision-readiness/promotion_evaluation?sku=SKU-A", headers=h).json()
    assert _items(promo)["price_variation"]["status"] == "PASS"  # the demo has promotion weeks on SKU-A


def test_request_submission_and_reevaluation(client, demo):
    h = demo["h"]
    r = client.post("/api/v1/decision-requests", headers=h, json={
        "decision_type": "inventory_replenishment", "sku": "SKU-A", "as_of": "2027-01-05",
        "question": "How much basmati rice should we order?"})
    assert r.status_code == 201, r.text
    req = r.json()
    first = req["snapshots"][0]
    # 36 days after the last snapshot: stock and cash are too old to use
    assert req["readiness_status"] == "INSUFFICIENT" and req["recommended_action"] == "REQUEST_INFORMATION"
    assert {x["key"] for x in first["content"]["requests"]} == {"on_hand", "cash_position"}

    for key, value in (("on_hand_qty", 40), ("cash_balance", 1_600_000)):
        r = client.post(f"/api/v1/decision-requests/{req['id']}/submissions", headers=h,
                        json={"item_key": key, "value": value, "note": "test count"})
        assert r.status_code == 201, r.text
    done = r.json()
    assert done["evaluations"] == 3 and len(done["submissions"]) == 2
    last = done["snapshots"][-1]
    assert last["readiness_status"] == "CONDITIONAL"  # demand is still old, so not READY
    assert _items(last["content"])["on_hand"]["basis"] == "submitted"
    assert last["content_hash"] != first["content_hash"]
    assert last["content"]["model"]["alternatives"][0]["order_qty"] > 0  # 40 units left: an order is needed

    lst = client.get("/api/v1/decision-requests", headers=h).json()
    assert lst["total"] == 1 and lst["items"][0]["evaluations"] == 3

    again = client.post(f"/api/v1/decision-requests/{req['id']}/evaluate", headers=h).json()
    assert again["evaluations"] == 4 and again["snapshots"][-1]["content_hash"] == last["content_hash"]

    audit = client.get("/api/v1/audit-logs?limit=50", headers=h).json()["items"]
    actions = [a["action"] for a in audit]
    assert actions.count("evidence.evaluated") == 4 and actions.count("evidence.submitted") == 2


def test_validation_and_isolation(client, demo):
    h = demo["h"]
    bad = client.get("/api/v1/decision-readiness/pricing?sku=SKU-A", headers=h)
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "unsupported_decision_type"
    req = client.post("/api/v1/decision-requests", headers=h,
                      json={"decision_type": "inventory_replenishment", "sku": "SKU-B"}).json()
    r = client.post(f"/api/v1/decision-requests/{req['id']}/submissions", headers=h,
                    json={"item_key": "price", "value": 1})
    assert r.status_code == 422 and r.json()["error"]["code"] == "not_submittable"
    r = client.post(f"/api/v1/decision-requests/{req['id']}/submissions", headers=h,
                    json={"item_key": "lead_time_days", "value": -3})
    assert r.status_code == 422 and r.json()["error"]["code"] == "out_of_range"

    other = register_and_login(client, email="other@example.com")
    oh = org_headers(other, create_org(client, other, name="Other Co"))
    assert client.get(f"/api/v1/decision-requests/{req['id']}", headers=oh).status_code == 404
    empty = client.get("/api/v1/decision-readiness/inventory_replenishment?sku=SKU-A", headers=oh).json()
    assert empty["readiness_status"] == "INSUFFICIENT" and empty["recommended_action"] == "ABSTAIN"

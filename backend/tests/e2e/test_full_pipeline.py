"""End to end through the public API: the 16 capabilities of the definition of done, in the order a user meets them.

One organization goes from registration to an exported decision report. Each block is labelled with its
definition-of-done number (docs/PROGRESS.md).
"""

from datetime import date, timedelta

from tests.conftest import create_org, org_headers, register_and_login


def _job(client, h, r):
    assert r.status_code == 202, r.text
    j = client.get(f"/api/v1/jobs/{r.json()['id']}", headers=h).json()
    assert j["status"] == "succeeded", j
    return j


def test_full_pipeline(client):
    # 1 register and sign in; 2 create an organization (the owner), plus a finance manager to approve
    owner = register_and_login(client, name="Owner")
    assert client.get("/api/v1/auth/me", headers=owner["headers"]).status_code == 200
    org = create_org(client, owner, "E2E Retail (synthetic)")
    h = org_headers(owner, org)
    fm = register_and_login(client, name="Finance")
    assert client.post(f"/api/v1/organizations/{org}/members", json={"email": fm["email"], "role":
                                                                     "finance_manager"}, headers=h).status_code in (
        200, 201)
    hf = org_headers(fm, org)

    # 3 upload business datasets: the synthetic company through the ingestion pipeline, plus a user CSV
    _job(client, h, client.post("/api/v1/demo/abc-retail", headers=h))
    csv = "sku,name,unit_cost,unit_price\nSKU-Z,Jaggery 1kg,40,58\n"
    r = client.post("/api/v1/datasets/upload", data={"kind": "products"}, files={"file": ("p.csv", csv.encode())},
                    headers=h)
    assert r.status_code == 201, r.text
    vid = r.json()["version"]["id"]
    _job(client, h, client.post(f"/api/v1/datasets/versions/{vid}/commit", headers=h))

    # 4 inspect and validate imported records
    v = client.get(f"/api/v1/datasets/versions/{vid}", headers=h).json()["version"]
    assert v["accepted_rows"] == 1 and v["rejected_rows"] == 0
    assert client.get(f"/api/v1/datasets/versions/{vid}/rows", headers=h).json()["items"]

    # 5 reconstructed P2P / O2C workflows and 6 financially reconciled state (both come from a reconciliation run)
    _job(client, h, client.post("/api/v1/reconciliation/runs", headers=h))
    ov = client.get("/api/v1/processes/overview", headers=h).json()
    assert ov["process"]["processes"]["P2P"]["variants"] and ov["process"]["processes"]["O2C"]["dfg"]
    tb = client.get("/api/v1/ledger/trial-balance", headers=h).json()
    assert tb and client.get("/api/v1/overview/kpis", headers=h).status_code == 200
    assert client.get("/api/v1/graph/summary", headers=h).status_code == 200

    # 7 submit a decision request; 8 evidence readiness; 9 missing information and reasons
    reqs = {}
    for sku in ("SKU-A", "SKU-C"):
        r = client.post("/api/v1/decision-requests", headers=h,
                        json={"decision_type": "inventory_replenishment", "sku": sku})
        assert r.status_code == 201, r.text
        reqs[sku] = r.json()["snapshots"][-1]
    assert reqs["SKU-A"]["readiness_status"] == "READY"
    c = reqs["SKU-C"]
    assert c["readiness_status"] == "CONDITIONAL" and c["content"]["reasons"]
    assert any(i["status"] != "PASS" for i in c["content"]["items"])

    # 10 compare causally informed intervention alternatives
    est = _job(client, h, client.post("/api/v1/interventions/estimate", json={
        "target_sku": "SKU-A", "substitute_sku": "SKU-B", "complement_sku": "SKU-C", "promotion_days": 7},
        headers=h))
    iv = client.get(f"/api/v1/interventions/{est['result']['intervention_id']}", headers=h).json()
    assert iv["status"] == "succeeded" and iv["label"]

    # 11 a feasible action sequence
    j = _job(client, h, client.post("/api/v1/plans/optimize", headers=h, json={
        "horizon_days": 21, "demand_uplift": 1.0, "skus": ["SKU-A", "SKU-B", "SKU-C", "SKU-D"]}))
    pid = j["result"]["plan_id"]
    plan = client.get(f"/api/v1/plans/{pid}", headers=h).json()
    assert plan["outcome"] == "FEASIBLE" and plan["recommended"]

    # 12 stress-test the plan
    _job(client, h, client.post(f"/api/v1/plans/{pid}/simulate", headers=h,
                                json={"scenarios": ["base", "supplier_delay"], "runs": 2}))

    # 13 approve, reject or modify
    d = client.post("/api/v1/decisions", json={"plan_id": pid, "rationale": "E2E"}, headers=h).json()
    alt = client.post("/api/v1/decisions", json={"plan_id": pid, "alternative": "cash_conservative"},
                      headers=h).json()
    assert client.post(f"/api/v1/decisions/{alt['id']}/reject", json={"comment": "prefer balanced"},
                       headers=hf).json()["status"] == "rejected"
    r = client.post(f"/api/v1/decisions/{d['id']}/approve", json={"acknowledge_warnings": True}, headers=hf)
    assert r.status_code == 200 and r.json()["status"] == "approved", r.text
    d = r.json()
    po = next(a for a in d["record"]["plan"]["actions"] if a["action"] == "place_purchase_order")
    r = client.post(f"/api/v1/decisions/{d['id']}/execution", headers=h, json={
        "event_type": "order_placed", "action_seq": po["seq"],
        "event_date": (date.fromisoformat(po["date"]) + timedelta(days=1)).isoformat(), "quantity": po["qty"]})
    assert r.status_code == 201, r.text

    # 14 a persistent Decision Assurance Record that verifies
    a = client.get(f"/api/v1/decisions/{d['id']}/assurance", headers=h).json()
    assert a["verification"]["intact"]

    # 15 compare planned vs simulated outcomes (observed needs post-plan data; covered in test_outcome_observed)
    _job(client, h, client.post(f"/api/v1/decisions/{d['id']}/outcomes", headers=h,
                                json={"kind": "SIMULATED", "runs": 4, "seed": 1}))
    o = client.get(f"/api/v1/decisions/{d['id']}/outcomes", headers=h).json()[0]
    assert o["result"]["label"] == "SIMULATED" and "vs_baseline" in o["result"]

    # 16 export decision and business reports
    for key, fmt, extra in (("decision_record", "html", f"&decision_id={d['id']}"),
                            ("decision_register", "csv", ""), ("executive_summary", "json", "")):
        r = client.get(f"/api/v1/reports/{key}?format={fmt}{extra}", headers=h)
        assert r.status_code == 200 and r.content, (key, r.text[:200])

    # the whole journey is in the audit trail
    acts = {x["action"] for x in client.get("/api/v1/audit-logs?limit=200", headers=h).json()["items"]}
    assert {"decision.created", "decision.approved", "decision.rejected", "report.exported"} <= acts

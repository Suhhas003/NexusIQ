"""C4 API end to end on the synthetic ABC Retail demo: inputs, optimise, stress test, C3 link, access."""

from tests.conftest import create_org, org_headers, register_and_login


def _job(client, h, r):
    assert r.status_code == 202, r.text
    return client.get(f"/api/v1/jobs/{r.json()['id']}", headers=h).json()


def test_plan_lifecycle_on_demo(client):
    u = register_and_login(client)
    org = create_org(client, u)
    h = org_headers(u, org)
    assert _job(client, h, client.post("/api/v1/demo/abc-retail", headers=h))["status"] == "succeeded"

    inp = client.get("/api/v1/plans/inputs?horizon_days=21", headers=h).json()
    assert len(inp["products"]) == 8 and inp["min_cash"] == 500000 and inp["is_synthetic"] is True
    c = next(x for x in inp["products"] if x["sku"] == "SKU-C")
    assert c["supplier"] == "SUP-03" and "median observed" in c["sources"]["lead"]  # SUP-03 lead time not declared
    assert any("SUP-03" in w for w in inp["warnings"])
    opts = client.get("/api/v1/plans/options", headers=h).json()
    assert len(opts["scenarios"]) == 9 and "balanced" in opts["alternatives"]

    body = {"horizon_days": 21, "demand_uplift": 1.0, "skus": ["SKU-A", "SKU-B", "SKU-C", "SKU-D"]}
    job = _job(client, h, client.post("/api/v1/plans/optimize", json=body, headers=h))
    assert job["status"] == "succeeded", job
    pid = job["result"]["plan_id"]
    d = client.get(f"/api/v1/plans/{pid}", headers=h).json()
    assert d["outcome"] == "FEASIBLE" and d["recommended"] == "balanced" and len(d["content_hash"]) == 64
    r = d["result"]
    assert [a["key"] for a in r["alternatives"]] == ["balanced", "cash_conservative", "service_first",
                                                      "reorder_point_baseline"]
    bal = r["alternatives"][0]
    assert bal["feasible"] and all(ch["passed"] for ch in bal["checks"])
    assert bal["actions"][0]["action"] in ("place_purchase_order", "no_order")
    assert r["label"] == "OPTIMISED_ON_FORECAST" and r["demand_basis"] == "PREDICTIVE"
    assert len(bal["series"]["cash"]) == 21

    sim = _job(client, h, client.post(f"/api/v1/plans/{pid}/simulate",
                                      json={"scenarios": ["base", "late_collection"], "runs": 2}, headers=h))
    assert sim["status"] == "succeeded", sim
    d = client.get(f"/api/v1/plans/{pid}", headers=h).json()
    sr = d["scenario_runs"][0]
    assert sr["alternative_key"] == "balanced" and sr["result"]["label"] == "SIMULATED"
    rows = {x["scenario"]: x for x in sr["result"]["scenarios"]}
    assert rows["late_collection"]["as_planned"]["lowest_cash_worst"] < rows["base"]["as_planned"]["lowest_cash_worst"]

    lst = client.get("/api/v1/plans", headers=h).json()
    assert lst["total"] == 1 and lst["items"][0]["stale"] is False
    logs = [x["action"] for x in client.get("/api/v1/audit-logs?limit=50", headers=h).json()["items"]]
    assert "plan.optimized" in logs and "plan.simulated" in logs

    # a C3 promotion analysis feeds the plan: promoted product's demand and price change for the promotion days
    est = _job(client, h, client.post("/api/v1/interventions/estimate", json={
        "target_sku": "SKU-A", "substitute_sku": "SKU-B", "complement_sku": "SKU-C", "promotion_days": 7}, headers=h))
    iid = est["result"]["intervention_id"]
    job = _job(client, h, client.post("/api/v1/plans/optimize", json={**body, "intervention_id": iid}, headers=h))
    d2 = client.get(f"/api/v1/plans/{job['result']['plan_id']}", headers=h).json()
    src = d2["result"]["inputs"]["sources"]["intervention"]
    assert src["label"] == "PREDICTIVE_ESTIMATE" and src["days"] == 7 and len(src["applied"]) == 3
    a = next(x for x in d2["result"]["inputs"]["products"] if x["sku"] == "SKU-A")
    assert a["promo_price"] < a["price"]

    # errors and access
    r = client.post(f"/api/v1/plans/{pid}/simulate", json={"alternative": "nope"}, headers=h)
    assert r.status_code == 422 and r.json()["error"]["code"] == "unknown_alternative"
    job = _job(client, h, client.post("/api/v1/plans/optimize", json={"skus": ["NOPE"]}, headers=h))
    assert job["status"] == "failed" and job["error"].startswith("unknown_sku")
    admin = register_and_login(client)
    client.post(f"/api/v1/organizations/{org}/members", json={"email": admin["email"], "role": "admin"}, headers=h)
    ha = org_headers(admin, org)
    assert client.get("/api/v1/plans", headers=ha).status_code == 200
    assert client.post("/api/v1/plans/optimize", json={}, headers=ha).status_code == 403
    other = register_and_login(client)
    ho = org_headers(other, create_org(client, other, "Other"))
    assert client.get(f"/api/v1/plans/{pid}", headers=ho).status_code == 404
    assert client.post(f"/api/v1/plans/{pid}/simulate", json={}, headers=ho).status_code == 404


def test_inputs_without_data_is_a_clear_error(client):
    u = register_and_login(client)
    h = org_headers(u, create_org(client, u, "Empty"))
    r = client.get("/api/v1/plans/inputs", headers=h)
    assert r.status_code == 422 and r.json()["error"]["code"] == "no_snapshot"

"""Shared setup for the C5 tests: a demo organization with a plan, a stress test and a second approver."""

from tests.conftest import create_org, org_headers, register_and_login

SKUS = ["SKU-A", "SKU-B", "SKU-C", "SKU-D"]


def job(client, h, r):
    assert r.status_code == 202, r.text
    return client.get(f"/api/v1/jobs/{r.json()['id']}", headers=h).json()


def setup_org(client, *, evidence: bool = True, stress: bool = True, second_approver: bool = True) -> dict:
    owner = register_and_login(client)
    org = create_org(client, owner)
    h = org_headers(owner, org)
    assert job(client, h, client.post("/api/v1/demo/abc-retail", headers=h))["status"] == "succeeded"
    if evidence:  # evidence is READY only once reconciliation has run; SKU-C is CONDITIONAL in the demo
        assert job(client, h, client.post("/api/v1/reconciliation/runs", headers=h))["status"] == "succeeded"
        for sku in ("SKU-A", "SKU-C"):
            r = client.post("/api/v1/decision-requests", headers=h,
                            json={"decision_type": "inventory_replenishment", "sku": sku})
            assert r.status_code == 201, r.text
    j = job(client, h, client.post("/api/v1/plans/optimize", headers=h,
                                   json={"horizon_days": 21, "demand_uplift": 1.0, "skus": SKUS}))
    assert j["status"] == "succeeded", j
    pid = j["result"]["plan_id"]
    if stress:
        s = job(client, h, client.post(f"/api/v1/plans/{pid}/simulate", headers=h,
                                       json={"scenarios": ["base", "late_collection"], "runs": 2}))
        assert s["status"] == "succeeded", s
    out = {"owner": owner, "org": org, "h": h, "plan_id": pid}
    if second_approver:
        fm = register_and_login(client)
        r = client.post(f"/api/v1/organizations/{org}/members", json={"email": fm["email"], "role":
                                                                      "finance_manager"}, headers=h)
        assert r.status_code in (200, 201), r.text
        out["fm"], out["hf"] = fm, org_headers(fm, org)
        an = register_and_login(client)
        client.post(f"/api/v1/organizations/{org}/members", json={"email": an["email"], "role": "analyst"},
                    headers=h)
        out["ha"] = org_headers(an, org)
    return out

"""Synthetic ABC Retail generator and the demo seed that loads it through the real ingestion pipeline."""

from decimal import Decimal

from app.services.synthetic.abc_retail import generate
from tests.conftest import create_org, org_headers, register_and_login


def test_generator_is_deterministic_and_internally_consistent():
    files_a, m_a = generate(42)
    files_b, m_b = generate(42)
    assert [c for *_, c in files_a] == [c for *_, c in files_b]
    assert generate(7)[1]["closing_cash"] != m_a["closing_cash"]
    assert m_a["synthetic"] is True
    for sku, inv in m_a["inventory"].items():
        assert inv["opening"] + inv["receipts"] - inv["shipped"] == inv["closing"], sku
    assert Decimal(m_a["opening_cash"]) + Decimal(m_a["cash_in"]) - Decimal(m_a["cash_out"]) == Decimal(
        m_a["closing_cash"])
    assert {i["type"] for i in m_a["injected_issues"]} == {"missing_evidence", "unmatched_reference",
                                                            "duplicate_key", "price_variance"}


def test_demo_seed_loads_through_pipeline_and_surfaces_injected_issues(client):
    u = register_and_login(client)
    org = create_org(client, u)
    h = org_headers(u, org)
    r = client.post("/api/v1/demo/abc-retail", headers=h)
    assert r.status_code == 202
    job = client.get(f"/api/v1/jobs/{r.json()['id']}", headers=h).json()
    assert job["status"] == "succeeded", job
    res = job["result"]
    by_kind = {d["kind"]: d for d in res["datasets"]}
    rc = res["manifest"]["row_counts"]

    # every generated file was ingested; only the injected duplicate payment is rejected
    assert by_kind["payments"]["rejected"] == 1 and by_kind["payments"]["accepted"] == rc["payments"] - 1
    assert all(d["rejected"] == 0 for k, d in by_kind.items() if k != "payments")
    assert by_kind["goods_receipts"]["warnings"] >= 1  # GRN-99999 -> PO-99999 unmatched

    counts = client.get("/api/v1/entities", headers=h).json()
    assert counts["suppliers"] == 3 and counts["products"] == 8 and counts["customers"] == 12
    assert counts["goods_receipts"] == rc["goods_receipts"]  # unmatched receipt retained as exception
    assert counts["process_events"] == rc["event_log"]
    assert counts["sales_order_lines"] == rc["sales_orders"]

    sup = client.get("/api/v1/entities/suppliers", headers=h).json()["items"]
    s3 = next(s for s in sup if s["code"] == "SUP-03")
    assert s3["lead_time_days"] is None and s3["payment_terms_days"] is None and s3["is_synthetic"] is True

    datasets = client.get("/api/v1/datasets", headers=h).json()
    assert datasets["total"] == 12 and all(d["is_synthetic"] for d in datasets["items"])

    # loading again is idempotent: identical files are skipped
    job2 = client.get(f"/api/v1/jobs/{client.post('/api/v1/demo/abc-retail', headers=h).json()['id']}",
                      headers=h).json()
    assert job2["status"] == "succeeded"
    assert all("skipped" in d for d in job2["result"]["datasets"])
    assert client.get("/api/v1/entities", headers=h).json() == counts


def test_demo_requires_inr_org(client):
    u = register_and_login(client)
    r = client.post("/api/v1/organizations", json={"name": "USD Co", "base_currency": "USD"}, headers=u["headers"])
    h = org_headers(u, r.json()["id"])
    job = client.get(f"/api/v1/jobs/{client.post('/api/v1/demo/abc-retail', headers=h).json()['id']}",
                     headers=h).json()
    assert job["status"] == "failed" and "currency_mismatch" in job["error"]

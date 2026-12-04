"""C1 end to end: load the synthetic demo through ingestion, reconcile it through the API, check every injected
issue is found (and nothing else is reported as an error), and exercise ledger, process and graph endpoints."""

from decimal import Decimal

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
    seed = _job(client, h, client.post("/api/v1/demo/abc-retail", headers=h))
    assert seed["status"] == "succeeded", seed
    job = _job(client, h, client.post("/api/v1/reconciliation/runs", headers=h))
    assert job["status"] == "succeeded", job
    return {"u": u, "org": org, "h": h, "manifest": seed["result"]["manifest"], "run_id": job["result"]["run_id"]}


def test_reconciliation_finds_exactly_the_injected_issues(client, demo):
    h, m = demo["h"], demo["manifest"]
    run = client.get("/api/v1/reconciliation/runs/latest", headers=h).json()
    assert run["status"] == "succeeded" and run["is_synthetic"] and not run["stale"]
    s = run["summary"]
    assert s["trial_balance"]["balanced"]
    assert (run["period_start"], run["period_end"]) == ("2026-09-01", "2026-11-30")

    # Every error-level exception is one of the injected problems.
    errs = client.get(f"/api/v1/reconciliation/runs/{run['id']}/exceptions?severity=error", headers=h).json()
    found = {(e["code"], e["object_key"]) for e in errs["items"]}
    variance_inv = next(i["key"] for i in m["injected_issues"] if i["type"] == "price_variance")
    po_of_variance = next(x for x in errs["items"] if x["code"] == "price_variance")
    assert variance_inv in po_of_variance["details"]["invoices"]
    assert found == {("receipt_without_po", "GRN-99999/SKU-D"), ("inventory_mismatch", "SKU-D@MAIN"),
                     ("price_variance", po_of_variance["object_key"])}
    mismatch = next(x for x in errs["items"] if x["code"] == "inventory_mismatch")
    assert Decimal(mismatch["quantity"]) == Decimal("-40")  # the 40 units of GRN-99999 are not in the stock count
    po_row = next(r for r in run["summary"]["purchase_orders"] if r["po_number"] == po_of_variance["object_key"])
    received, invoiced = Decimal(po_row["received_value"]), Decimal(po_row["invoiced"])
    assert po_row["status"] == "over_invoiced"
    assert Decimal(po_of_variance["amount"]) == invoiced - received > 0
    assert abs((invoiced - received) / received - Decimal("0.06")) < Decimal("0.001")  # the injected 6 %

    # Ledger and roll-forwards agree with the generator's own closing positions.
    assert Decimal(s["kpis"]["cash"]) == Decimal(m["closing_cash"])
    assert s["cash_rollforward"][0]["ok"] is True
    assert s["checks"]["ledger_balance"]["status"] == "pass"
    assert s["checks"]["process_conformance"]["status"] == "pass"  # generated events follow the reference order
    for r in s["inventory_rollforward"]:
        exp = m["inventory"][r["sku"]]
        assert Decimal(r["opening"]) == exp["opening"] and Decimal(r["snapshot_closing"]) == exp["closing"]

    # Slow-paying customers show up as overdue receivables; SUP-03's undisclosed lead time is observed.
    overdue = client.get(f"/api/v1/reconciliation/runs/{run['id']}/exceptions?code=overdue_receivable",
                         headers=h).json()["items"]
    assert {"CUST-006", "CUST-012"} <= {x["object_key"] for x in overdue}
    sup3 = next(x for x in s["suppliers"] if x["supplier"] == "SUP-03")
    assert sup3["declared_lead_time_days"] is None and sup3["observed_lead_time_days"]["count"] > 0


def test_ledger_endpoints(client, demo):
    h = demo["h"]
    tb = client.get("/api/v1/ledger/trial-balance", headers=h).json()
    assert tb["balanced"] and tb["total_debit"] == tb["total_credit"]
    opening = client.get("/api/v1/ledger/trial-balance?as_of=2026-08-31", headers=h).json()
    assert {a["account"] for a in opening["accounts"]} == {"1000", "1200", "3000"}
    e = client.get("/api/v1/ledger/entries?source_key=GRN-99999", headers=h).json()
    assert e["total"] == 1 and e["items"][0]["rule"] == "GR"
    assert {p["account"] for p in e["items"][0]["postings"]} == {"1200", "2100"}
    cash = client.get("/api/v1/ledger/entries?account=1000&limit=5", headers=h).json()
    assert cash["total"] > 200 and all(any(p["account"] == "1000" for p in x["postings"]) for x in cash["items"])
    k = client.get("/api/v1/overview/kpis", headers=h).json()
    assert k["available"] and k["is_synthetic"] and k["ledger_balanced"] and len(k["weekly"]) == 13
    pm = k["purchase_match"]
    assert pm["total"] == pm["matched"] + pm["in_progress"] + pm["mismatched"] and pm["mismatched"] == 1
    t = k["trend"]  # 90-day period: 12 complete weeks, so week 12 is compared with week 11
    assert (t["week"], t["previous_week"]) == (12, 11)
    w11, w12 = k["weekly"][10], k["weekly"][11]
    assert t["revenue_pct"] == round((float(w12["revenue"]) - float(w11["revenue"])) / float(w11["revenue"]) * 100, 1)


def test_processes_case_and_graph(client, demo):
    h = demo["h"]
    ov = client.get("/api/v1/processes/overview", headers=h).json()
    p2p, o2c = ov["process"]["processes"]["P2P"], ov["process"]["processes"]["O2C"]
    assert p2p["engine"].startswith("pm4py") and p2p["variants"][0]["cases"] > 0 and o2c["dfg"]
    case = client.get("/api/v1/processes/cases/PO-00001", headers=h).json()
    assert case["process"] == "P2P" and case["events"][0]["activity"] == "Create Purchase Order"
    assert {j["rule"] for j in case["journal_entries"]} >= {"GR", "AP_INV"}
    assert client.get("/api/v1/processes/cases/NOPE", headers=h).status_code == 404

    summ = client.get("/api/v1/graph/summary", headers=h).json()
    assert "purchase_order:PO-99999" in summ["missing_nodes"]
    hits = client.get("/api/v1/graph/nodes?q=SUP-03", headers=h).json()
    assert hits[0]["id"] == "supplier:SUP-03"
    imp = client.get("/api/v1/graph/impact?node=supplier:SUP-03&depth=3", headers=h).json()
    assert imp["affected_products"] and imp["by_type"]["purchase_order"]["count"] > 0
    nb = client.get("/api/v1/graph/neighborhood?node=product:SKU-A&depth=1&limit=40", headers=h).json()
    assert nb["truncated"] and len(nb["nodes"]) == 40
    assert client.get("/api/v1/graph/impact?node=supplier:NOPE", headers=h).status_code == 404


def test_run_becomes_stale_after_new_data_and_old_postings_are_pruned(client, demo):
    h = demo["h"]
    csv_text = "sku,name,unit_cost,unit_price\nNEW-1,New item,5,8\n"
    up = client.post("/api/v1/datasets/upload", data={"kind": "products", "dataset_name": "Extra"},
                     files={"file": ("p.csv", csv_text.encode())}, headers=h).json()
    _job(client, h, client.post(f"/api/v1/datasets/versions/{up['version']['id']}/commit", headers=h))
    assert client.get("/api/v1/reconciliation/runs/latest", headers=h).json()["stale"] is True
    job = _job(client, h, client.post("/api/v1/reconciliation/runs", headers=h))
    runs = client.get("/api/v1/reconciliation/runs", headers=h).json()
    assert runs["total"] == 2 and runs["items"][0]["id"] == job["result"]["run_id"]
    assert runs["items"][0]["stale"] is False and runs["items"][1]["stale"] is True
    old = runs["items"][1]["id"]
    assert client.get(f"/api/v1/ledger/trial-balance?run_id={old}", headers=h).status_code == 410
    assert client.get(f"/api/v1/reconciliation/runs/{old}/exceptions", headers=h).json()["total"] > 0  # kept


def test_permissions_and_isolation(client, demo):
    h = demo["h"]
    analyst = register_and_login(client)
    r = client.post(f"/api/v1/organizations/{demo['org']}/members", json={"email": analyst["email"], "role": "analyst"},
                    headers=h)
    assert r.status_code in (200, 201), r.text
    ha = org_headers(analyst, demo["org"])
    assert client.post("/api/v1/reconciliation/runs", headers=ha).status_code == 403  # no finance:reconcile
    assert client.get("/api/v1/reconciliation/runs/latest", headers=ha).status_code == 200  # finance:read
    other = register_and_login(client)
    ho = org_headers(other, create_org(client, other, "Other Org"))
    assert client.get(f"/api/v1/reconciliation/runs/{demo['run_id']}", headers=ho).status_code == 404
    assert client.get("/api/v1/reconciliation/runs/latest", headers=ho).json()["error"]["code"] == "no_reconciliation"
    assert client.get("/api/v1/overview/kpis", headers=ho).json() == {"available": False,
                                                                      "reason": "No reconciliation run yet"}
    job = _job(client, ho, client.post("/api/v1/reconciliation/runs", headers=ho))
    assert job["status"] == "failed" and job["error"].startswith("no_data")
    assert client.get("/api/v1/reconciliation/runs", headers=ho).json()["items"][0]["status"] == "failed"


def test_reset_removes_only_synthetic_data(client, demo):
    h = demo["h"]
    real = "sku,name,unit_cost,unit_price\nREAL-1,Real item,5,8\n"
    up = client.post("/api/v1/datasets/upload", data={"kind": "products", "dataset_name": "Real products"},
                     files={"file": ("p.csv", real.encode())}, headers=h).json()
    _job(client, h, client.post(f"/api/v1/datasets/versions/{up['version']['id']}/commit", headers=h))
    analyst = register_and_login(client)
    client.post(f"/api/v1/organizations/{demo['org']}/members", json={"email": analyst["email"], "role": "analyst"},
                headers=h)
    assert client.post("/api/v1/demo/abc-retail/reset", headers=org_headers(analyst, demo["org"])).status_code == 403
    r = client.post("/api/v1/demo/abc-retail/reset", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["removed"]["datasets"] == 12 and r.json()["removed"]["reconciliation_runs"] == 1
    counts = client.get("/api/v1/entities", headers=h).json()
    assert counts["products"] == 1 and sum(counts.values()) == 1
    ds = client.get("/api/v1/datasets", headers=h).json()
    assert [d["name"] for d in ds["items"]] == ["Real products"]
    reload = _job(client, h, client.post("/api/v1/demo/abc-retail", headers=h))
    assert reload["status"] == "succeeded" and not any("skipped" in d for d in reload["result"]["datasets"])

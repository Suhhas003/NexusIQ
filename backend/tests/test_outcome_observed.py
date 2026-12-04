"""C5 observed outcome end to end: data for the plan period is imported through the Data Hub after the decision, and
the evaluation compares it with the prediction (the plan's own opening snapshot does not count as an outcome)."""

from datetime import date, timedelta

from tests.c5_helpers import job, setup_org


def _upload_commit(client, h, kind, csv):
    r = client.post("/api/v1/datasets/upload", data={"kind": kind},
                    files={"file": (f"{kind}.csv", csv.encode())}, headers=h)
    assert r.status_code in (200, 201), r.text
    vid = r.json()["version"]["id"]
    j = job(client, h, client.post(f"/api/v1/datasets/versions/{vid}/commit", headers=h))
    assert j["status"] == "succeeded", j


def test_observed_outcome_from_imported_data(client):
    s = setup_org(client, evidence=False, stress=False, second_approver=False)
    h = s["h"]
    d = client.post("/api/v1/decisions", json={"plan_id": s["plan_id"]}, headers=h).json()
    assert client.post(f"/api/v1/decisions/{d['id']}/approve", json={"acknowledge_warnings": True},
                       headers=h).status_code == 200
    start = date.fromisoformat(d["record"]["data"]["plan_start"])

    lines = ["so_number,customer_code,sku,quantity,unit_price,order_date"]
    for t in range(1, 7):  # six days of sales after the plan start
        day = (start + timedelta(days=t)).isoformat()
        lines.append(f"SO-OBS-{t:03d},CUST-001,SKU-A,12,100,{day}")
        lines.append(f"SO-OBS-{t:03d},CUST-001,SKU-B,5,100,{day}")
    _upload_commit(client, h, "sales_orders", "\n".join(lines) + "\n")
    cash_day = (start + timedelta(days=6)).isoformat()
    _upload_commit(client, h, "cash_balance", f"as_of,amount,min_cash_reserve\n{cash_day},1500000,500000\n")

    o = job(client, h, client.post(f"/api/v1/decisions/{d['id']}/outcomes", headers=h, json={"kind": "OBSERVED"}))
    assert o["status"] == "succeeded", o
    r = client.get(f"/api/v1/decisions/{d['id']}/outcomes", headers=h).json()[0]["result"]
    assert r["verdict"] == "PARTIAL_WINDOW" and r["observed_days"] == 7 and r["label"] == "OBSERVED"
    cash = next(w for w in r["waterfalls"] if w["metric"] == "cash")
    assert cash["day"] == 6 and cash["observed"] == 1_500_000.0
    parts = cash["predicted"] + cash["execution_effect"] + cash["demand_effect"] + cash["unexplained"]
    assert abs(parts - cash["observed"]) < 1e-6
    assert cash["execution_effect"] == 0  # nothing was recorded as executed differently
    per = {x["sku"]: x for x in r["per_sku"]}
    assert per["SKU-A"]["observed_sales"] == 72 and per["SKU-A"]["observed"]
    assert per["SKU-C"]["observed_sales"] is None and not per["SKU-C"]["observed"]
    units = next(w for w in r["waterfalls"] if w["metric"] == "units_sold")
    assert units["skus"] == ["SKU-A", "SKU-B"]
    # the decision record is now stale (data changed) but still intact
    v = client.get(f"/api/v1/decisions/{d['id']}/assurance", headers=h).json()["verification"]
    assert v["intact"] and not v["data_current"]

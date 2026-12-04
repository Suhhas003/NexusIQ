"""C3 on organization data: panel construction, labels, spillover signs and impact, and the API end to end on the
synthetic ABC Retail demo (promotion on SKU-A, substitute SKU-B, complement SKU-C)."""

from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import pytest

from app.services.causal import engine, panel, spillover
from tests.conftest import create_org, org_headers, register_and_login


def fake_state(days=40, promo_days=frozenset(range(10, 16)) | frozenset(range(25, 31)), gap=frozenset()):
    """Target T, substitute S, complement C; T sells at 100 (90 on promotion days)."""
    orders, lines = [], []
    start = date(2026, 1, 1)
    for i in range(days):
        d = start + timedelta(days=i)
        promo = i in promo_days
        so = f"SO{i}"
        orders.append(NS(so_number=so, order_date=d))
        if i not in gap:
            lines.append(NS(so_number=so, sku="T", quantity=Decimal(10 if promo else 5), unit_price=Decimal("100"),
                            discount_pct=Decimal("0.10") if promo else Decimal("0")))
        lines.append(NS(so_number=so, sku="S", quantity=Decimal(3 if promo else 6), unit_price=Decimal("80"),
                        discount_pct=Decimal("0")))
        lines.append(NS(so_number=so, sku="C", quantity=Decimal(4 if promo else 2), unit_price=Decimal("20"),
                        discount_pct=Decimal("0")))
        orders.append(NS(so_number=f"X{i}", order_date=d))
        lines.append(NS(so_number=f"X{i}", sku="Z", quantity=Decimal(1), unit_price=Decimal(5),
                        discount_pct=Decimal(0)))
    products = [NS(sku="T", name="Target", unit_price=Decimal(100), unit_cost=Decimal(70), substitute_sku="S",
                   complement_sku="C"),
                NS(sku="S", name="Sub", unit_price=Decimal(80), unit_cost=Decimal(60), substitute_sku=None,
                   complement_sku=None),
                NS(sku="C", name="Comp", unit_price=Decimal(20), unit_cost=Decimal(12), substitute_sku=None,
                   complement_sku=None)]
    inv = [NS(sku="T", as_of=date(2026, 2, 9), on_hand_qty=Decimal(50)),
           NS(sku="S", as_of=date(2026, 2, 9), on_hand_qty=Decimal(500)),
           NS(sku="C", as_of=date(2026, 2, 9), on_hand_qty=Decimal(500))]
    return NS(sales_orders=orders, so_lines=lines, products=products, inventory=inv, is_synthetic=False,
              fingerprint="fp", tz=ZoneInfo("UTC"))


def test_panel_detects_price_cuts_and_builds_adjustment():
    p = panel.build(fake_state(), "T", "S", "C", threshold=0.05, adjustment=["weekday", "trend", "traffic_proxy"])
    assert len(p.data) == 40 and int(p.data["promo"].sum()) == 12
    assert p.reference_price == 100 and p.promo_price == pytest.approx(90) and p.discount_depth == pytest.approx(0.1)
    assert {"trend", "traffic_proxy"} <= set(p.confounders) and sum(c.startswith("wd_") for c in p.confounders) == 6
    assert p.data["traffic_proxy"].eq(1).all()  # the X orders; the order containing T is excluded
    assert p.data.loc[p.data["promo"] == 1, "substitute"].eq(3).all()


def test_days_without_target_sale_carry_status_forward():
    p = panel.build(fake_state(gap=frozenset({12, 20})), "T", None, None)
    by_day = {r.day.day: r for r in p.data.itertuples()}
    assert by_day[13].promo == 1 and by_day[21].promo == 0 and by_day[13].target == 0.0


def test_candidates_list_promoted_products():
    c = panel.candidates(fake_state())
    assert c == [{"sku": "T", "name": "Target", "sales_days": 40, "price_cut_days": 12, "substitute_sku": "S",
                  "complement_sku": "C"}]


def test_labels_and_spillover_signs():
    st = fake_state()
    unconfirmed = engine.analyse_org(st, target="T", substitute="S", complement="C", threshold=0.05,
                                     adjustment=["weekday", "trend"], assumptions_confirmed=False, days=10)
    assert unconfirmed["label"] == "PREDICTIVE_ESTIMATE"
    assert any("Not confirmed" in r for r in unconfirmed["reasons"])
    confirmed = engine.analyse_org(st, target="T", substitute="S", complement="C", threshold=0.05,
                                   adjustment=["weekday", "trend"], assumptions_confirmed=True, days=10)
    assert confirmed["label"] == "CAUSAL_ESTIMATE", confirmed["checks"]
    est = {(r["role"], r["estimator"]): r["ate"] for r in confirmed["estimates"]}
    assert est[("target", "backdoor")] == pytest.approx(5, abs=0.01)
    assert est[("substitute", "backdoor")] == pytest.approx(-3, abs=0.01)
    assert est[("complement", "backdoor")] == pytest.approx(2, abs=0.01)
    imp = confirmed["impact"]
    assert imp["estimator_used"] == {"target": "backdoor", "substitute": "backdoor", "complement": "backdoor"}
    lines = {x["role"]: x for x in imp["lines"]}
    # target: 10 days x (10 x (90-70) - 5 x (100-70)) = 500; substitute: -3 x 20 x 10 = -600; complement 2 x 8 x 10
    assert lines["target"]["margin_change"]["p50"] == pytest.approx(500, abs=1)
    assert lines["substitute"]["margin_change"]["p50"] == pytest.approx(-600, abs=1)
    assert lines["complement"]["margin_change"]["p50"] == pytest.approx(160, abs=1)
    assert imp["net_margin_change"]["p50"] == pytest.approx(60, abs=2)
    assert lines["target"]["units_over_promotion"] == 100 and lines["target"]["stock_sufficient"] is False
    assert lines["substitute"]["stock_sufficient"] is True
    assert confirmed["design_reference"] is None
    assert engine.content_hash(engine.clean(confirmed)) == engine.content_hash(engine.clean(confirmed))


def test_insufficient_when_too_few_promoted_days():
    c = engine.analyse_org(fake_state(promo_days=frozenset({5, 6})), target="T", substitute=None, complement=None,
                           threshold=0.05, adjustment=["trend"], assumptions_confirmed=True, days=7)
    assert c["label"] == "INSUFFICIENT_DATA" and c["estimates"] == [] and c["impact"] is None


def test_impact_uncertainty_widens_with_interval():
    eff = {"target": {"ate": 5.0, "ci_low": 1.0, "ci_high": 9.0}}
    products = {"T": {"unit_price": 100.0, "unit_cost": 70.0}}
    r = spillover.impact(eff, {"target": 5.0}, products, {"target": "T"}, 0.1, 10, {"T": None})
    n = r["net_margin_change"]
    assert n["p05"] < n["p50"] < n["p95"] and 0 < n["prob_positive"] < 1
    assert r["lines"][0]["stock_sufficient"] is None


# ---------- API on the synthetic demo ----------

def _job(client, h, r):
    assert r.status_code == 202, r.text
    return client.get(f"/api/v1/jobs/{r.json()['id']}", headers=h).json()


@pytest.fixture()
def demo(client):
    u = register_and_login(client)
    org = create_org(client, u)
    h = org_headers(u, org)
    assert _job(client, h, client.post("/api/v1/demo/abc-retail", headers=h))["status"] == "succeeded"
    return {"u": u, "org": org, "h": h}


def test_api_estimate_on_demo(client, demo):
    h = demo["h"]
    c = client.get("/api/v1/interventions/candidates", headers=h).json()
    a = next(x for x in c["items"] if x["sku"] == "SKU-A")
    assert a["substitute_sku"] == "SKU-B" and a["complement_sku"] == "SKU-C" and a["price_cut_days"] >= 20
    assert c["default_adjustment"] == ["weekday", "trend"]

    body = {"target_sku": "SKU-A", "substitute_sku": "SKU-B", "complement_sku": "SKU-C"}
    job = _job(client, h, client.post("/api/v1/interventions/estimate", json=body, headers=h))
    assert job["status"] == "succeeded", job
    iid = job["result"]["intervention_id"]
    d = client.get(f"/api/v1/interventions/{iid}", headers=h).json()
    assert d["label"] == "PREDICTIVE_ESTIMATE" and d["is_synthetic"] is True and d["status"] == "succeeded"
    assert len(d["estimates"]) == 9 and len(d["content_hash"]) == 64
    r = d["result"]
    assert r["panel"]["promoted_days"] >= 25 and r["panel"]["discount_depth"] == pytest.approx(0.1, abs=0.005)
    est = {(e["role"], e["estimator"]): e for e in d["estimates"]}
    assert est[("target", "backdoor")]["ate"] > 0 and est[("target", "backdoor")]["ci_low"] > 0
    assert est[("substitute", "backdoor")]["ate"] < 0 and est[("complement", "backdoor")]["ate"] > 0
    assert any(x["test"] == "placebo_treatment" for x in est[("target", "backdoor")]["refutations"])
    assert r["design_reference"]["effect_pct"] == {"target": 45.0, "substitute": -25.0, "complement": 30.0}
    assert r["impact"]["lines"][0]["sku"] == "SKU-A" and r["impact"]["lines"][0]["on_hand"] is not None

    body["assumptions_confirmed"] = True
    job = _job(client, h, client.post("/api/v1/interventions/estimate", json=body, headers=h))
    d2 = client.get(f"/api/v1/interventions/{job['result']['intervention_id']}", headers=h).json()
    assert d2["label"] == "CAUSAL_ESTIMATE", d2["result"]["checks"]

    lst = client.get("/api/v1/interventions", headers=h).json()
    assert lst["total"] == 2 and lst["items"][0]["stale"] is False
    logs = client.get("/api/v1/audit-logs?limit=50", headers=h).json()["items"]
    assert sum(x["action"] == "intervention.estimated" for x in logs) == 2


def test_api_benchmark_validation_and_access(client, demo):
    h = demo["h"]
    job = _job(client, h, client.post("/api/v1/interventions/benchmark",
                                      json={"stores": 10, "weeks": 30, "seed": 4}, headers=h))
    assert job["status"] == "succeeded", job
    d = client.get(f"/api/v1/interventions/{job['result']['intervention_id']}", headers=h).json()
    assert d["source"] == "synthetic_benchmark" and d["label"] == "CAUSAL_ESTIMATE"
    assert all(e["true_ate"] is not None for e in d["estimates"])
    assert set(d["result"]["mean_abs_pct_error"]) == {"naive", "backdoor", "dml"}
    assert d["result"]["mean_abs_pct_error"]["naive"] > d["result"]["mean_abs_pct_error"]["dml"]

    r = client.post("/api/v1/interventions/estimate", json={"target_sku": "SKU-A", "substitute_sku": "SKU-A"},
                    headers=h)
    assert r.status_code == 422 and r.json()["error"]["code"] == "duplicate_sku"
    job = _job(client, h, client.post("/api/v1/interventions/estimate", json={"target_sku": "NOPE"}, headers=h))
    assert job["status"] == "failed" and job["error"].startswith("unknown_sku")

    admin = register_and_login(client)  # Admin manages the workspace but has no decision:create
    client.post(f"/api/v1/organizations/{demo['org']}/members", json={"email": admin["email"], "role": "admin"},
                headers=h)
    ha = org_headers(admin, demo["org"])
    assert client.get("/api/v1/interventions", headers=ha).status_code == 200
    assert client.post("/api/v1/interventions/benchmark", json={}, headers=ha).status_code == 403

    other = register_and_login(client)
    ho = org_headers(other, create_org(client, other, "Other"))
    assert client.get(f"/api/v1/interventions/{d['id']}", headers=ho).status_code == 404
    assert client.get("/api/v1/interventions", headers=ho).json()["total"] == 0

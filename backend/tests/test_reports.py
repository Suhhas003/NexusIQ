"""Reports Centre: catalogue, CSV / JSON / HTML exports, formula-injection safety, permissions and audit."""

import csv
import io

from app.services.reports.catalogue import safe_cell, to_csv
from tests.c5_helpers import setup_org
from tests.conftest import org_headers, register_and_login


def test_reports_export(client):
    s = setup_org(client, second_approver=False)
    h = s["h"]
    d = client.post("/api/v1/decisions", json={"plan_id": s["plan_id"], "rationale": "<script>x</script>"},
                    headers=h).json()

    cat = client.get("/api/v1/reports", headers=h).json()
    keys = {r["key"] for r in cat}
    assert {"executive_summary", "decision_record", "decision_register", "decision_actions", "inventory_position",
            "reconciliation_exceptions", "trial_balance", "audit_trail"} == keys

    r = client.get(f"/api/v1/reports/decision_record?format=html&decision_id={d['id']}", headers=h)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    body = r.text
    assert "Decision Assurance Record DAR-0001" in body and "Integrity verification" in body
    assert "&lt;script&gt;" in body and "<script>x" not in body  # user text is escaped
    assert "SYNTHETIC" in body and d["record_hash"] in body
    j = client.get(f"/api/v1/reports/decision_record?format=json&decision_id={d['id']}", headers=h).json()
    assert j["meta"]["data_label"] == "SYNTHETIC" and j["report"]["verification"]["intact"]
    anchors = j["report"]["verification"]["anchors"]
    assert anchors["approval"]["count"] >= 1 and anchors["approval"]["head"] in body  # the export keeps the heads
    assert "Chain anchors at export" in body

    r = client.get("/api/v1/reports/decision_register?format=csv", headers=h)
    assert r.status_code == 200 and 'filename="decision-register.csv"' in r.headers["content-disposition"]
    rows = [x for x in csv.reader(io.StringIO(r.text)) if x and not x[0].startswith("#")]
    assert rows[0][:3] == ["ref", "title", "status"] and rows[1][0] == "DAR-0001"

    r = client.get(f"/api/v1/reports/decision_actions?format=csv&decision_id={d['id']}", headers=h)
    assert r.status_code == 200 and "place_purchase_order" in r.text
    inv = client.get("/api/v1/reports/inventory_position?format=json", headers=h).json()
    assert len(inv["report"]) >= 8 and all(x["value_at_cost"] is not None for x in inv["report"])
    tb = client.get("/api/v1/reports/trial_balance?format=json", headers=h).json()
    assert tb["report"]["balanced"] is True
    assert client.get("/api/v1/reports/reconciliation_exceptions?format=csv", headers=h).status_code == 200
    ex = client.get("/api/v1/reports/executive_summary?format=html", headers=h)
    assert ex.status_code == 200 and "Reconciled KPIs" in ex.text and "Decision pipeline" in ex.text

    # errors
    assert client.get("/api/v1/reports/nope", headers=h).status_code == 404
    r = client.get("/api/v1/reports/decision_register?format=html", headers=h)
    assert r.status_code == 422 and r.json()["error"]["code"] == "unsupported_format"
    r = client.get("/api/v1/reports/decision_record?format=html", headers=h)
    assert r.status_code == 422 and r.json()["error"]["code"] == "decision_required"

    # an analyst can export, but not the audit trail
    an = register_and_login(client)
    client.post(f"/api/v1/organizations/{s['org']}/members", json={"email": an["email"], "role": "analyst"},
                headers=h)
    ha = org_headers(an, s["org"])
    assert client.get("/api/v1/reports/audit_trail?format=csv", headers=ha).status_code == 403
    assert next(x for x in client.get("/api/v1/reports", headers=ha).json() if x["key"] == "audit_trail")[
        "allowed"] is False
    a = client.get("/api/v1/reports/audit_trail?format=json", headers=h).json()
    assert any(x["action"] == "report.exported" for x in a["report"])


def test_csv_formula_injection_is_neutralised():
    assert safe_cell("=HYPERLINK(\"x\")") == "'=HYPERLINK(\"x\")"
    assert safe_cell("+cmd") == "'+cmd" and safe_cell("@SUM(A1)") == "'@SUM(A1)"
    assert safe_cell("-12.5") == "-12.5" and safe_cell(3) == 3
    out = to_csv(["a"], [{"a": "=1+1"}], {"report": "x"})
    assert out.splitlines()[-1] == "'=1+1"

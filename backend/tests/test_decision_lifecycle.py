"""C5 decision lifecycle through the API: create a Decision Assurance Record, approval gates, approve / reject /
modify, execution events with deviations, outcome evaluations, permissions and isolation."""

from datetime import date, timedelta

from tests.c5_helpers import job, setup_org
from tests.conftest import create_org, org_headers, register_and_login


def test_decision_lifecycle(client):
    s = setup_org(client)
    h, hf, ha = s["h"], s["hf"], s["ha"]

    # an analyst creates the decision from the planner's recommendation
    r = client.post("/api/v1/decisions", json={"plan_id": s["plan_id"], "rationale": "Cover the uplift"}, headers=ha)
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["ref"] == "DAR-0001" and d["status"] == "pending_approval" and d["alternative_key"] == "balanced"
    rec = d["record"]
    kinds = sorted(a["kind"] for a in rec["artifacts"])
    assert kinds == ["evidence_snapshot", "evidence_snapshot", "plan", "scenario_run"]
    assert {e["sku"]: e["readiness_status"] for e in rec["evidence"]} == {"SKU-A": "READY", "SKU-C": "CONDITIONAL"}
    assert rec["labels"]["plan"] == "OPTIMISED_ON_FORECAST" and rec["labels"]["stress"] == "SIMULATED"
    assert rec["labels"]["data"] == "SYNTHETIC" and rec["caveats"]
    assert d["approvals"][0]["action"] == "submitted" and d["approvals"][0]["prev_hash"] is None
    assert d["gates"] is None  # analysts cannot approve, so no gate preview

    # the assurance record verifies
    a = client.get(f"/api/v1/decisions/{d['id']}/assurance", headers=h).json()
    assert a["verification"]["intact"] and a["verification"]["data_current"]
    assert all(x["passed"] for x in a["verification"]["artifacts"])

    # analysts cannot approve; approval needs acknowledgement of the warnings
    assert client.post(f"/api/v1/decisions/{d['id']}/approve", json={}, headers=ha).status_code == 403
    det = client.get(f"/api/v1/decisions/{d['id']}", headers=hf).json()
    gates = {g["gate"]: g for g in det["gates"]}
    assert gates["record_integrity"]["passed"] and gates["plan_feasible"]["passed"]
    assert gates["separation_of_duties"]["passed"]  # the finance manager did not create it
    assert not gates["synthetic_data"]["passed"] and det["gate_summary"]["needs_acknowledgement"]
    assert gates["evidence_readiness"]["severity"] == "warning" and "SKU-C" in gates["evidence_readiness"]["detail"]
    r = client.post(f"/api/v1/decisions/{d['id']}/approve", json={"comment": "ok"}, headers=hf)
    assert r.status_code == 409 and r.json()["error"]["code"] == "acknowledgement_required"

    # the requester cannot approve their own decision while another approver exists
    d2 = client.post("/api/v1/decisions", json={"plan_id": s["plan_id"], "alternative": "cash_conservative"},
                     headers=hf).json()
    assert d2["ref"] == "DAR-0002"
    r = client.post(f"/api/v1/decisions/{d2['id']}/approve", json={"acknowledge_warnings": True}, headers=hf)
    assert r.status_code == 409 and r.json()["error"]["code"] == "approval_blocked"
    assert "separation_of_duties" in r.json()["error"]["message"]
    r = client.post(f"/api/v1/decisions/{d2['id']}/reject", json={"comment": "We prefer balanced"}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    assert client.post(f"/api/v1/decisions/{d2['id']}/approve", json={"acknowledge_warnings": True},
                       headers=h).status_code == 409

    r = client.post(f"/api/v1/decisions/{d['id']}/approve", json={"comment": "Approved with caveats",
                                                                 "acknowledge_warnings": True}, headers=hf)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["status"] == "approved" and [x["action"] for x in d["approvals"]] == ["submitted", "approved"]
    assert d["approvals"][1]["prev_hash"] == d["approvals"][0]["entry_hash"]
    assert any(g["gate"] == "synthetic_data" for g in d["approvals"][1]["gates"])

    # execution: first order placed 2 days late, received short; a note
    start = date.fromisoformat(d["record"]["data"]["plan_start"])
    po = next(x for x in d["record"]["plan"]["actions"] if x["action"] == "place_purchase_order")
    planned = date.fromisoformat(po["date"])
    r = client.post(f"/api/v1/decisions/{d['id']}/execution", headers=ha, json={
        "event_type": "order_received", "action_seq": po["seq"], "event_date": po["arrival_date"], "quantity": 1})
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_placed"
    r = client.post(f"/api/v1/decisions/{d['id']}/execution", headers=ha, json={
        "event_type": "order_placed", "action_seq": po["seq"], "event_date": (planned + timedelta(days=2)).isoformat(),
        "quantity": po["qty"], "amount": po["amount"]})
    assert r.status_code == 201, r.text
    assert r.json()["deviation"]["days_late"] == 2 and r.json()["prev_hash"] is None
    r = client.post(f"/api/v1/decisions/{d['id']}/execution", headers=ha, json={
        "event_type": "order_placed", "action_seq": po["seq"], "event_date": planned.isoformat()})
    assert r.status_code == 409 and r.json()["error"]["code"] == "duplicate_event"
    arrival = start + timedelta(days=po["day"] + 2 + (date.fromisoformat(po["arrival_date"]) - planned).days)
    r = client.post(f"/api/v1/decisions/{d['id']}/execution", headers=ha, json={
        "event_type": "order_received", "action_seq": po["seq"], "event_date": arrival.isoformat(),
        "quantity": po["qty"] * 0.5})
    dev = r.json()["deviation"]
    assert r.status_code == 201 and dev["days_late"] == 2 and dev["qty_diff"] == -po["qty"] * 0.5
    r = client.post(f"/api/v1/decisions/{d['id']}/execution", headers=ha, json={
        "event_type": "payment_made", "action_seq": po["seq"], "event_date": planned.isoformat()})
    assert r.status_code == 422 and r.json()["error"]["code"] == "event_action_mismatch"
    r = client.post(f"/api/v1/decisions/{d['id']}/execution", headers=ha, json={
        "event_type": "note", "event_date": planned.isoformat(), "note": "Supplier confirmed balance next week"})
    assert r.status_code == 201
    r = client.post(f"/api/v1/decisions/{d['id']}/execution", headers=ha, json={
        "event_type": "order_placed", "action_seq": 999, "event_date": planned.isoformat()})
    assert r.status_code == 422 and r.json()["error"]["code"] == "unknown_action"
    det = client.get(f"/api/v1/decisions/{d['id']}", headers=h).json()
    assert det["status"] == "executing" and len(det["execution_events"]) == 3
    first = next(x for x in det["executed"]["status"] if x["seq"] == po["seq"])
    assert first["status"] == "received" and first["delivery_delay"] == 0 and first["delivered_share"] == 0.5

    # outcome evaluation: simulated (with the matched baseline) and observed (no data after the plan start)
    o = job(client, h, client.post(f"/api/v1/decisions/{d['id']}/outcomes", headers=h,
                                   json={"kind": "SIMULATED", "runs": 4}))
    assert o["status"] == "succeeded", o
    o2 = job(client, h, client.post(f"/api/v1/decisions/{d['id']}/outcomes", headers=h, json={"kind": "OBSERVED"}))
    assert o2["status"] == "succeeded", o2
    outs = client.get(f"/api/v1/decisions/{d['id']}/outcomes", headers=h).json()
    sim = next(x for x in outs if x["kind"] == "SIMULATED")["result"]
    assert sim["label"] == "SIMULATED" and sim["runs"] == 4 and sim["caveat"]
    assert set(sim["vs_baseline"]["profit"]) == {"mean", "low", "high", "n"}
    assert sim["verdict"] in ("MET_PREDICTION", "BELOW_PREDICTION", "CASH_RESERVE_BREACHED")
    assert next(x for x in sim["execution"] if x["seq"] == po["seq"])["delivered_share"] == 0.5
    obs = next(x for x in outs if x["kind"] == "OBSERVED")
    assert obs["verdict"] == "NO_OBSERVATIONS" and obs["result"]["coverage"] == 0.0

    # close; the trails still verify; audit
    r = client.post(f"/api/v1/decisions/{d['id']}/close", json={"comment": "Cycle complete"}, headers=hf)
    assert r.status_code == 200 and r.json()["status"] == "closed"
    v = client.get(f"/api/v1/decisions/{d['id']}/assurance", headers=h).json()["verification"]
    assert v["intact"] and "3 entries" in v["checks"][2]["detail"] and "3 entries" in v["checks"][3]["detail"]
    logs = {x["action"] for x in client.get("/api/v1/audit-logs?limit=100", headers=h).json()["items"]}
    assert {"decision.created", "decision.approved", "decision.rejected", "decision.execution_recorded",
            "decision.outcome_evaluated", "decision.closed"} <= logs

    lst = client.get("/api/v1/decisions?status=closed,rejected", headers=h).json()
    assert lst["total"] == 2 and {x["ref"] for x in lst["items"]} == {"DAR-0001", "DAR-0002"}

    # isolation
    other = register_and_login(client)
    ho = org_headers(other, create_org(client, other, "Other"))
    assert client.get(f"/api/v1/decisions/{d['id']}", headers=ho).status_code == 404
    assert client.post("/api/v1/decisions", json={"plan_id": s["plan_id"]}, headers=ho).status_code == 404


def test_modify_creates_a_rechecked_revision(client):
    s = setup_org(client, evidence=False, stress=False)
    h, hf = s["h"], s["hf"]
    d = client.post("/api/v1/decisions", json={"plan_id": s["plan_id"]}, headers=h).json()
    orders = d["record"]["plan"]["orders"]
    assert orders
    gates = {g["gate"]: g for g in client.get(f"/api/v1/decisions/{d['id']}", headers=hf).json()["gates"]}
    assert not gates["evidence_readiness"]["passed"] and not gates["stress_tested"]["passed"]

    # drop every order: the evaluator re-checks the revision, which now misses the service level
    r = client.post(f"/api/v1/decisions/{d['id']}/modify", json={"orders": [], "comment": "Hold all orders"},
                    headers=hf)
    assert r.status_code == 201, r.text
    rev = r.json()
    assert rev["ref"] == "DAR-0001 r2" and rev["parent_id"] == d["id"] and rev["status"] == "pending_approval"
    assert rev["record"]["plan"]["modified"] and len(rev["record"]["plan"]["modifications"]) == len(orders)
    assert rev["record"]["plan"]["feasible"] is False
    old = client.get(f"/api/v1/decisions/{d['id']}", headers=h).json()
    assert old["status"] == "superseded" and old["approvals"][-1]["action"] == "modified"
    assert old["children"] == [rev["id"]]
    r = client.post(f"/api/v1/decisions/{rev['id']}/approve", json={"acknowledge_warnings": True}, headers=h)
    assert r.status_code == 409 and "plan_feasible" in r.json()["error"]["message"]

    # a feasible modification: same orders, one line 10 % larger
    big = [dict(o) for o in orders]
    big[0]["qty"] = int(big[0]["qty"] * 1.1) + 1
    r = client.post(f"/api/v1/decisions/{rev['id']}/modify", json={"orders": big, "comment": "Round up"},
                    headers=hf)
    rev3 = r.json()
    assert r.status_code == 201 and rev3["ref"] == "DAR-0001 r3" and rev3["record"]["plan"]["feasible"]
    assert rev3["record"]["plan"]["modifications"] == [{"sku": big[0]["sku"], "day": big[0]["day"],
                                                         "before": orders[0]["qty"], "after": big[0]["qty"]}]
    r = client.post(f"/api/v1/decisions/{rev3['id']}/modify", json={"orders": big, "comment": "Same"}, headers=hf)
    assert r.status_code == 422 and r.json()["error"]["code"] == "no_change"
    bad = [{"sku": "SKU-A", "day": 20, "qty": 5}]
    r = client.post(f"/api/v1/decisions/{rev3['id']}/modify", json={"orders": bad, "comment": "Late"}, headers=hf)
    assert r.status_code == 422 and r.json()["error"]["code"] == "arrives_after_horizon"
    r = client.post(f"/api/v1/decisions/{rev3['id']}/approve", json={"acknowledge_warnings": True}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "approved"


def test_self_approval_is_flagged_when_sole_approver(client):
    s = setup_org(client, evidence=False, stress=False, second_approver=False)
    h = s["h"]
    d = client.post("/api/v1/decisions", json={"plan_id": s["plan_id"]}, headers=h).json()
    det = client.get(f"/api/v1/decisions/{d['id']}", headers=h).json()
    sod = next(g for g in det["gates"] if g["gate"] == "separation_of_duties")
    assert sod["severity"] == "warning" and not sod["passed"]
    r = client.post(f"/api/v1/decisions/{d['id']}/approve", json={"acknowledge_warnings": True}, headers=h)
    assert r.status_code == 200
    # an admin can read but not create or approve
    admin = register_and_login(client)
    client.post(f"/api/v1/organizations/{s['org']}/members", json={"email": admin["email"], "role": "admin"},
                headers=h)
    ha = org_headers(admin, s["org"])
    assert client.get("/api/v1/decisions", headers=ha).status_code == 200
    assert client.post("/api/v1/decisions", json={"plan_id": s["plan_id"]}, headers=ha).status_code == 403

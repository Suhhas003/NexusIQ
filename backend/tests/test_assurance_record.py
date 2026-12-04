"""C5 assurance: the record and its cited artifacts are tamper-evident, trails are append-only and hash-chained,
stale data blocks approval, and the observed-outcome decomposition adds up."""

import uuid

import pytest
from sqlalchemy import delete, update

from app.models import Approval, Decision, EvidenceSnapshot, ExecutionEvent, Plan
from app.models.decision import AppendOnlyError
from app.services.decisions import outcomes as oc
from app.services.decisions import record as dar
from app.services.planner.evaluate import evaluate
from tests.c5_helpers import setup_org
from tests.planner_fixtures import item, problem, settings


def test_tampering_is_detected(client, db_session_factory):
    s = setup_org(client, stress=True, second_approver=False)
    h = s["h"]
    d = client.post("/api/v1/decisions", json={"plan_id": s["plan_id"]}, headers=h).json()
    url = f"/api/v1/decisions/{d['id']}/assurance"
    assert client.get(url, headers=h).json()["verification"]["intact"]

    with db_session_factory() as db:
        # trails refuse UPDATE and DELETE through the ORM
        a = db.query(Approval).filter_by(decision_id=d["id"]).one()
        a.comment = "edited"
        with pytest.raises(AppendOnlyError):
            db.flush()
        db.rollback()
        a = db.query(Approval).filter_by(decision_id=d["id"]).one()
        db.delete(a)
        with pytest.raises(AppendOnlyError):
            db.flush()
        db.rollback()

        # a raw SQL edit of the approval trail breaks the chain
        db.execute(update(Approval).where(Approval.decision_id == d["id"]).values(comment="rewritten"))
        db.commit()
    v = client.get(url, headers=h).json()["verification"]
    chk = {c["check"]: c for c in v["checks"]}
    assert not v["intact"] and not chk["approval_chain"]["passed"] and chk["record_hash"]["passed"]

    with db_session_factory() as db:
        # editing a cited evidence snapshot is detected through the artifact hash
        snap_id = next(a["id"] for a in d["record"]["artifacts"] if a["kind"] == "evidence_snapshot")
        snap = db.get(EvidenceSnapshot, snap_id)
        db.execute(update(EvidenceSnapshot).where(EvidenceSnapshot.id == snap.id)
                   .values(readiness_status="READY", content={**snap.content, "reasons": ["edited"]}))
        # and editing the record itself breaks its own hash
        dec = db.get(Decision, d["id"])
        rec = dict(dec.record)
        rec["plan"] = {**rec["plan"], "metrics": {**rec["plan"]["metrics"], "purchase_spend": 1.0}}
        db.execute(update(Decision).where(Decision.id == dec.id).values(record=rec))
        db.commit()
    v = client.get(url, headers=h).json()["verification"]
    chk = {c["check"]: c for c in v["checks"]}
    assert not chk["record_hash"]["passed"] and not chk["artifacts"]["passed"]
    bad = [a for a in v["artifacts"] if not a["passed"]]
    assert [a["kind"] for a in bad] == ["evidence_snapshot"]

    # a broken record cannot be approved
    r = client.post(f"/api/v1/decisions/{d['id']}/approve", json={"acknowledge_warnings": True}, headers=h)
    assert r.status_code == 409 and "record_integrity" in r.json()["error"]["message"]


def test_stale_data_blocks_approval(client, db_session_factory):
    s = setup_org(client, evidence=False, stress=False, second_approver=False)
    h = s["h"]
    d = client.post("/api/v1/decisions", json={"plan_id": s["plan_id"]}, headers=h).json()
    with db_session_factory() as db:  # simulate a newer committed dataset version
        db.execute(update(Decision).where(Decision.id == d["id"]).values(data_fingerprint="0" * 64))
        db.execute(update(Plan).where(Plan.id == s["plan_id"]).values(data_fingerprint="0" * 64))
        db.commit()
    det = client.get(f"/api/v1/decisions/{d['id']}", headers=h).json()
    assert det["stale"] and not det["can_approve"]
    assert "data_current" in det["gate_summary"]["blocking"]


def test_execution_chain_detects_deleted_event():
    class E:
        def __init__(self, seq, prev):
            from datetime import date
            self.seq, self.event_type, self.action_seq, self.sku = seq, "note", None, None
            self.event_date, self.quantity, self.amount = date(2026, 12, 1), None, None
            self.deviation, self.note, self.actor_user_id = {}, f"n{seq}", None
            from datetime import UTC, datetime
            self.created_at = datetime(2026, 12, 1, tzinfo=UTC)
            self.prev_hash = prev
            self.entry_hash = dar.entry_hash(prev, dar.execution_content(self))

    e1 = E(1, None)
    e2 = E(2, e1.entry_hash)
    e3 = E(3, e2.entry_hash)
    assert dar.verify_chain([e1, e2, e3], dar.execution_content)["passed"]
    r = dar.verify_chain([e1, e3], dar.execution_content)
    assert not r["passed"] and r["broken_at"] == 3
    assert ExecutionEvent.__tablename__ == "execution_events"

    # a truncated tail is still a valid chain; only the anchor (head hash and length) reveals it
    assert dar.verify_chain([e1, e2], dar.execution_content)["passed"]
    assert dar.verify_chain([e1, e2, e3], dar.execution_content, e3.entry_hash, 3)["passed"]
    r = dar.verify_chain([e1, e2], dar.execution_content, e3.entry_hash, 3)
    assert not r["passed"] and r["broken_at"] == 3 and "removed from the end" in r["detail"]
    # an anchor moved to a different hash is also a failure
    assert not dar.verify_chain([e1, e2, e3], dar.execution_content, e2.entry_hash, 3)["passed"]


def test_deleting_newest_trail_entry_is_detected(client, db_session_factory):
    s = setup_org(client, stress=True, second_approver=False)
    h = s["h"]
    d = client.post("/api/v1/decisions", json={"plan_id": s["plan_id"]}, headers=h).json()
    with db_session_factory() as db:
        row = db.get(Decision, uuid.UUID(d["id"]))
        assert (row.approval_count, row.approval_head) == (1, row.approvals[-1].entry_hash)
        assert row.execution_count == 0 and row.execution_head is None
        # raw SQL bypasses the ORM's append-only guard and removes the only (newest) approval
        db.execute(delete(Approval).where(Approval.decision_id == row.id))
        db.commit()
    v = client.get(f"/api/v1/decisions/{d['id']}/assurance", headers=h).json()["verification"]
    chk = {c["check"]: c for c in v["checks"]}
    assert not v["intact"] and not chk["approval_chain"]["passed"] and chk["execution_chain"]["passed"]
    assert v["anchors"]["approval"]["count"] == 1


def _record(p, orders, st):
    ev = evaluate(p, orders, st)
    return {"data": {"plan_start": p.start.isoformat()},
            "plan": {"orders": orders, "settings": dict(st.__dict__), "actions": [],
                     "metrics": {**ev["metrics"]}, "series": {"cash": ev["series"]["cash"], "cash_floor": 0}}}


def test_observed_decomposition_adds_up():
    p = problem([item("A", demand=10.0, on_hand=60, lead=3, terms=10, cost=50, price=100)], H=21,
                cash0=100_000, min_cash=10_000, lag=5)
    st = settings()
    orders = [{"sku": "A", "day": 2, "qty": 120}]
    rec = _record(p, orders, st)
    ex = {"orders": [{"sku": "A", "day": 4, "qty": 100}], "po_delay": {("A", 4): 1}, "po_share": {},
          "status": [], "events_recorded": 2}
    obs = {"last_day": 9, "sales": {"A": {t: 14.0 for t in range(10)}}, "cash": {9: 101_234.0},
           "stock": {"A": {9: 5.0}}, "is_synthetic": True}
    r = oc.observed(p, rec, ex, obs)
    assert r["verdict"] == "PARTIAL_WINDOW" and r["observed_days"] == 10 and abs(r["coverage"] - 10 / 21) < 1e-9
    assert r["label"] == "OBSERVED (synthetic data)"
    for w in r["waterfalls"]:
        total = w["predicted"] + w["execution_effect"] + w["demand_effect"] + w["unexplained"]
        assert abs(total - w["observed"]) < 1e-6
    cash = next(w for w in r["waterfalls"] if w["metric"] == "cash")
    assert cash["observed"] == 101_234.0 and cash["day"] == 9
    units = next(w for w in r["waterfalls"] if w["metric"] == "units_sold")
    assert units["observed"] == 140.0
    assert units["demand_effect"] > 0  # observed demand ran above forecast
    sku = r["per_sku"][0]
    assert sku["forecast_error"] == 40.0 and sku["observed_stock"] == 5.0
    assert r["matched_baseline"]["label"] == "SIMULATED_COUNTERFACTUAL"

    none = oc.observed(p, rec, ex, {"last_day": None, "sales": {}, "cash": {}, "stock": {}, "is_synthetic": False})
    assert none["verdict"] == "NO_OBSERVATIONS" and none["label"] == "OBSERVED"


def test_simulated_outcome_is_reproducible_and_paired():
    p = problem([item("A", demand=10.0, on_hand=40, lead=3, terms=10)], H=21, cash0=100_000, min_cash=10_000)
    st = settings()
    orders = [{"sku": "A", "day": 1, "qty": 150}]
    rec = _record(p, orders, st)
    ex = {"orders": orders, "po_delay": {}, "po_share": {}, "status": [], "events_recorded": 0}
    a = oc.simulated(p, rec, ex, scenario="base", runs=5, seed=3)
    b = oc.simulated(p, rec, ex, scenario="base", runs=5, seed=3)
    assert a["realised"] == b["realised"] and a["vs_baseline"] == b["vs_baseline"]
    assert a["vs_baseline"]["profit"]["n"] == 5 and a["vs_baseline"]["profit"]["low"] <= a["vs_baseline"]["profit"]["mean"]
    late = oc.simulated(p, rec, {**ex, "po_share": {("A", 1): 0.3}}, scenario="base", runs=5, seed=3)
    assert late["realised"]["fill_rate"] < a["realised"]["fill_rate"]  # a short delivery shows up

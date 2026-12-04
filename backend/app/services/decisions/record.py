"""Decision Assurance Record (DAR): composition, hash chains and verification.

The record is composed once, when the decision is created, and never edited. It cites each upstream artifact by id
and by the SHA-256 hash that artifact stored when it was made:

* the evidence snapshots of the products in the plan;
* the C3 intervention;
* the C4 plan;
* the stress test of the chosen alternative.

`verify` checks the following:

1. The record still hashes to its stored hash.
2. Every cited artifact still exists, and its stored content still hashes to the hash the record cites.
3. The approval and execution chains are unbroken and end at the decision's anchors: each entry's hash covers its
   content and the previous entry's hash, and the anchor (head hash and length, kept on the decision row) shows
   whether entries were removed from the end.
4. Whether the organization's data has changed since the decision. This is informational: it makes the record
   *stale* but not *broken*.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Decision,
    DecisionRequest,
    EvidenceSnapshot,
    Intervention,
    Plan,
    ScenarioRun,
    User,
)
from app.services.c1.state import current_fingerprint
from app.services.c2 import engine as c2
from app.services.planner import engine as c4
from app.services.planner.problem import Settings

SCHEMA = "nexusiq-dar-1"

CAVEATS = [
    "The plan is optimised on a demand forecast; it is not a guarantee of the outcome.",
    "Stress-test results are SIMULATED: they show how the plan behaves under modelled disruptions, not what will "
    "happen.",
    "A later difference between predicted and realised outcomes is not, by itself, the causal effect of this "
    "decision: demand, suppliers and customers also change. Outcome evaluations separate the parts that can be "
    "measured and label the rest as unexplained.",
    "Numbers in this record were computed by the NexusIQ engines named in it; no language model computed or "
    "edited them.",
]


def canonical_hash(content: Any) -> str:
    return hashlib.sha256(json.dumps(content, sort_keys=True, default=str, separators=(",", ":")).encode()).hexdigest()


def entry_hash(prev: str | None, content: dict) -> str:
    """Hash of a chain entry: its content and the previous entry's hash."""
    return canonical_hash({"prev": prev, "content": content})


def approval_content(a) -> dict:
    return {"seq": a.seq, "action": a.action, "actor_user_id": str(a.actor_user_id) if a.actor_user_id else None,
            "actor_role": a.actor_role, "comment": a.comment, "gates": a.gates, "record_hash": a.record_hash,
            "created_at": _iso(a.created_at)}


def execution_content(e) -> dict:
    return {"seq": e.seq, "event_type": e.event_type, "action_seq": e.action_seq, "sku": e.sku,
            "event_date": e.event_date.isoformat(), "quantity": e.quantity, "amount": e.amount,
            "deviation": e.deviation, "note": e.note,
            "actor_user_id": str(e.actor_user_id) if e.actor_user_id else None, "created_at": _iso(e.created_at)}


def _iso(ts: datetime) -> str:
    if ts.tzinfo is None:  # SQLite returns naive UTC
        ts = ts.replace(tzinfo=UTC)
    return ts.astimezone(UTC).isoformat(timespec="microseconds")


# ---------- composition ----------

def evidence_for_plan(db: Session, org_id, plan: Plan) -> list[EvidenceSnapshot]:
    """Latest evidence snapshot of each replenishment decision request for a product in the plan."""
    skus = {it["sku"] for it in (plan.problem or {}).get("items", [])}
    reqs = db.scalars(select(DecisionRequest).where(DecisionRequest.organization_id == org_id,
                                                    DecisionRequest.decision_type == "inventory_replenishment")
                      .order_by(DecisionRequest.created_at)).all()
    latest: dict[str, EvidenceSnapshot] = {}
    for r in reqs:
        sku = (r.scope or {}).get("sku")
        if sku in skus and r.snapshots:
            snap = r.snapshots[-1]
            if sku not in latest or snap.created_at >= latest[sku].created_at:
                latest[sku] = snap
    return [latest[k] for k in sorted(latest)]


def chosen_alternative(plan: Plan, key: str, orders: list[dict] | None) -> tuple[dict, list[dict]]:
    """The plan alternative, re-evaluated by the independent evaluator when the orders were modified."""
    alt = next(a for a in plan.result["alternatives"] if a["key"] == key)
    if orders is None:
        return alt, []
    p = c4.problem_from_dict(plan.problem)
    st = Settings(**alt["settings"])
    new = c4.clean(c4._alternative(p, key, alt["description"] + " (modified)", st, orders, "modified", None, None))
    return new, diff_orders(alt["orders"], orders)


def diff_orders(before: list[dict], after: list[dict]) -> list[dict]:
    key = lambda o: (o["sku"], o["day"])  # noqa: E731
    b, a = {key(o): o["qty"] for o in before}, {key(o): o["qty"] for o in after}
    out = []
    for k in sorted(set(b) | set(a)):
        if b.get(k) != a.get(k):
            out.append({"sku": k[0], "day": k[1], "before": b.get(k, 0), "after": a.get(k, 0)})
    return out


def _stress_summary(run: ScenarioRun) -> dict:
    rows = []
    for r in run.result["scenarios"]:
        ap, rp = r["as_planned"], r.get("replanned")
        rows.append({"scenario": r["scenario"], "name": r["name"],
                     "fill_rate": ap["fill_rate_mean"], "profit_mean": ap["profit_mean"],
                     "profit_p05": ap["profit_p05"], "lowest_cash_worst": ap["lowest_cash_worst"],
                     "runs_with_breach": ap["runs_with_breach"],
                     "replanned_fill_rate": rp["fill_rate_mean"] if rp else None,
                     "replanned_runs_with_breach": rp["runs_with_breach"] if rp else None})
    return {"scenario_run_id": str(run.id), "alternative": run.alternative_key, "runs": run.result["runs"],
            "seed": run.result["seed"], "label": run.result["label"], "scenarios": rows,
            "worst_case": run.result["worst_case"]}


def compose(db: Session, *, org_id, number: int, revision: int, parent_id, title: str, rationale: str | None,
            plan: Plan, alt: dict, modifications: list[dict], run: ScenarioRun | None,
            snapshots: list[EvidenceSnapshot], user: User, created_at: datetime, currency: str) -> dict:
    res = plan.result
    fp_now = current_fingerprint(db, org_id)
    artifacts = [{"kind": "plan", "id": str(plan.id), "content_hash": plan.content_hash,
                  "engine_version": res["engine_version"], "created_at": _iso(plan.created_at)}]
    evidence = []
    for s in snapshots:
        artifacts.append({"kind": "evidence_snapshot", "id": str(s.id), "content_hash": s.content_hash,
                          "engine_version": s.model_version, "created_at": _iso(s.created_at)})
        failed = [{"key": i["key"], "label": i["label"], "status": i["status"], "hard": i["hard"]}
                  for i in s.content.get("items", []) if i["status"] != "PASS"]
        evidence.append({"sku": s.content["scope"]["sku"], "request_id": str(s.request_id),
                         "snapshot_id": str(s.id), "seq": s.seq, "readiness_status": s.readiness_status,
                         "recommended_action": s.recommended_action, "reasons": s.content.get("reasons", []),
                         "not_passed": failed, "data_fingerprint": s.data_fingerprint,
                         "same_data_as_plan": s.data_fingerprint == plan.data_fingerprint})
    causal = None
    if plan.intervention_id:
        iv = db.get(Intervention, plan.intervention_id)
        if iv is not None:
            artifacts.append({"kind": "intervention", "id": str(iv.id), "content_hash": iv.content_hash,
                              "engine_version": (iv.result or {}).get("engine_version"),
                              "created_at": _iso(iv.created_at)})
            causal = {"intervention_id": str(iv.id), "label": iv.label, "target_sku": iv.target_sku,
                      "substitute_sku": iv.substitute_sku, "complement_sku": iv.complement_sku,
                      "applied": res["inputs"]["sources"].get("intervention")}
    stress = None
    if run is not None:
        artifacts.append({"kind": "scenario_run", "id": str(run.id), "content_hash": run.content_hash,
                          "engine_version": run.result["engine_version"], "created_at": _iso(run.created_at)})
        stress = _stress_summary(run)
    return {
        "schema": SCHEMA,
        "decision": {"number": number, "revision": revision, "parent_id": str(parent_id) if parent_id else None,
                     "type": "inventory_replenishment", "title": title, "rationale": rationale,
                     "created_by": {"user_id": str(user.id), "name": user.full_name},
                     "created_at": _iso(created_at)},
        "data": {"fingerprint": plan.data_fingerprint, "fingerprint_at_decision": fp_now,
                 "plan_data_current": plan.data_fingerprint == fp_now, "is_synthetic": plan.is_synthetic,
                 "plan_start": res["inputs"]["start"], "plan_end": res["inputs"]["end"],
                 "horizon_days": res["inputs"]["horizon_days"], "currency": currency},
        "artifacts": artifacts,
        "evidence": evidence,
        "causal": causal,
        "plan": {
            "plan_id": str(plan.id), "alternative": alt["key"], "description": alt["description"],
            "kind": alt["kind"], "modified": bool(modifications), "modifications": modifications,
            "settings": alt["settings"], "feasible": alt["feasible"], "checks": alt["checks"],
            "metrics": alt["metrics"], "actions": alt["actions"], "orders": alt["orders"],
            "series": alt["series"], "recommended_by_planner": res["recommended"],
            "fallback_by_planner": res["fallback"], "planner_outcome": res["status"],
            "alternatives_considered": [
                {"key": a["key"], "kind": a["kind"], "feasible": a["feasible"],
                 "contribution": a["metrics"]["contribution"], "fill_rate": a["metrics"]["fill_rate"],
                 "lowest_cash": a["metrics"]["lowest_cash"], "purchase_spend": a["metrics"]["purchase_spend"]}
                for a in res["alternatives"]],
        },
        "stress": stress,
        "labels": {"plan": res["label"], "plan_note": res["label_note"], "demand_basis": res["demand_basis"],
                   "stress": stress["label"] if stress else None, "causal": causal["label"] if causal else None,
                   "data": "SYNTHETIC" if plan.is_synthetic else "OBSERVED_DATA"},
        "assumptions": res["assumptions"], "warnings": res["warnings"], "excluded": res["excluded"],
        "caveats": CAVEATS,
    }


# ---------- verification ----------

def _artifact_check(db: Session, a: dict) -> dict:
    model = {"plan": Plan, "evidence_snapshot": EvidenceSnapshot, "intervention": Intervention,
             "scenario_run": ScenarioRun}[a["kind"]]
    row = db.get(model, uuid.UUID(str(a["id"])))
    out = {"kind": a["kind"], "id": a["id"], "cited_hash": a["content_hash"]}
    if row is None:
        return {**out, "passed": False, "detail": "Artifact no longer exists"}
    if a["kind"] == "plan":
        recomputed = c4.content_hash({"problem": row.problem, "result": row.result})
    elif a["kind"] == "evidence_snapshot":
        recomputed = c2.content_hash(row.content)
    else:
        recomputed = c4.content_hash(row.result)
    ok = recomputed == a["content_hash"] == row.content_hash
    return {**out, "recomputed_hash": recomputed, "passed": ok,
            "detail": "Stored content matches the cited hash" if ok else "Content or hash differs from the record"}


def verify_chain(entries: list, content_fn, head: str | None = None, count: int | None = None) -> dict:
    """Check every link of a chain, then that the chain ends at its anchor (``head`` hash after ``count`` entries).

    Without the anchor a truncated tail still forms a valid chain. ``count=None`` skips the anchor check.
    """
    prev = None
    for e in entries:
        if e.prev_hash != prev or entry_hash(prev, content_fn(e)) != e.entry_hash:
            return {"passed": False, "entries": len(entries), "broken_at": e.seq,
                    "detail": f"Entry {e.seq} does not match its hash or the previous entry"}
        prev = e.entry_hash
    if count is not None and (len(entries) != count or prev != head):
        return {"passed": False, "entries": len(entries), "broken_at": min(len(entries), count) + 1, "head": prev,
                "detail": f"The chain has {len(entries)} entr{'y' if len(entries) == 1 else 'ies'} but its anchor "
                          f"records {count}: entries were removed from the end or the anchor was changed"}
    return {"passed": True, "entries": len(entries), "broken_at": None, "head": prev,
            "detail": f"{len(entries)} entr{'y' if len(entries) == 1 else 'ies'}, chain intact"
                      + (" and ends at its anchor" if count is not None else "")}


def anchor(d, chain: str, entry) -> None:
    """Move a decision's anchor for ``chain`` ("approval" or "execution") to a newly appended entry."""
    setattr(d, f"{chain}_head", entry.entry_hash)
    setattr(d, f"{chain}_count", entry.seq)


def verify(db: Session, d: Decision) -> dict:
    rec_ok = canonical_hash(d.record) == d.record_hash
    arts = [_artifact_check(db, a) for a in d.record.get("artifacts", [])]
    appr = verify_chain(list(d.approvals), approval_content, d.approval_head, d.approval_count)
    exe = verify_chain(list(d.execution_events), execution_content, d.execution_head, d.execution_count)
    fp = current_fingerprint(db, d.organization_id)
    current = d.data_fingerprint == fp
    checks = [
        {"check": "record_hash", "passed": rec_ok,
         "detail": "The record matches its SHA-256 hash" if rec_ok else "The record was changed after it was made"},
        {"check": "artifacts", "passed": all(a["passed"] for a in arts),
         "detail": f"{sum(a['passed'] for a in arts)} of {len(arts)} cited artifacts match their hashes"},
        {"check": "approval_chain", "passed": appr["passed"], "detail": appr["detail"]},
        {"check": "execution_chain", "passed": exe["passed"], "detail": exe["detail"]},
    ]
    return {"intact": all(c["passed"] for c in checks), "record_hash": d.record_hash, "checks": checks,
            "anchors": {"approval": {"head": d.approval_head, "count": d.approval_count},
                        "execution": {"head": d.execution_head, "count": d.execution_count}},
            "artifacts": arts, "data_current": current,
            "data_note": "Data unchanged since the plan" if current else
            "The organization's data changed after the plan was made: the record is intact but stale",
            "verified_at": datetime.now(UTC).isoformat(timespec="seconds")}

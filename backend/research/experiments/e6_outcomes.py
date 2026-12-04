"""E6 Outcome verification.

Two parts.

A. Policy-value estimation. The recommended plan and the B2 reorder-point baseline are executed in matched
   simulations by the real C5 outcome code (``outcomes.simulated``, common random numbers). The "true" difference
   in profit is estimated with 400 runs; the C5 default of 20 runs is repeated with independent seeds to measure the
   error and the coverage of its 95 % interval. Prediction error compares the plan's deterministic prediction with
   the 400-run mean.

B. Decision ledger integrity. A real decision is created, approved and executed through the API in a throwaway
   database. The record is checked for completeness, outcome replays for determinism, and the stored record, cited
   artifacts and both trails are tampered with by direct SQL (bypassing the application) to measure what
   verification detects. The ablation "no decision provenance" has no hashes, so it detects nothing by
   construction.
"""

from __future__ import annotations

import copy
import uuid
from dataclasses import asdict
from datetime import date, timedelta

import numpy as np
from sqlalchemy import delete, select, update

from app.models import Approval, Decision, ExecutionEvent, Plan, ScenarioRun
from app.services.decisions import outcomes as oc
from app.services.decisions import record as dar
from app.services.planner.evaluate import evaluate, floor_cash
from app.services.planner.problem import Settings
from research.common import Experiment, ci, rate, summary
from research.planning import make_world, policy_orders
from research.system import temp_system

SECTIONS = ["plan", "evidence", "stress", "data", "artifacts", "labels", "caveats"]


def _record(p, orders, st) -> dict:
    ev = evaluate(p, orders, st)
    return {"plan": {"settings": asdict(st), "metrics": ev["metrics"],
                     "series": {"cash": ev["series"]["cash"], "cash_floor": floor_cash(p, st)}}}


def part_a(seeds, reps, scenarios, truth_runs) -> list[dict]:
    out = []
    st = Settings()
    for seed in seeds:
        p = make_world(seed, cash_level=1.0, payables=0.4)
        orders, _ = policy_orders("NexusIQ", p)
        rec = _record(p, orders, st)
        ex = {"orders": orders, "po_delay": {}, "po_share": {}, "status": [], "events_recorded": 0}
        for sc in scenarios:
            truth = oc.simulated(p, rec, ex, scenario=sc, runs=truth_runs, seed=10_000 + seed)
            t = truth["vs_baseline"]["profit"]["mean"]
            for r in range(reps):
                e = oc.simulated(p, rec, ex, scenario=sc, runs=20, seed=seed * 100 + r)
                vb = e["vs_baseline"]["profit"]
                out.append({"seed": seed, "scenario": sc, "rep": r, "true_diff": t, "est_diff": vb["mean"],
                            "low": vb["low"], "high": vb["high"], "covers": vb["low"] <= t <= vb["high"],
                            "abs_error": abs(vb["mean"] - t), "ci_width": vb["high"] - vb["low"],
                            "sign_ok": np.sign(vb["mean"]) == np.sign(t) or abs(t) < 1e-9,
                            "predicted_profit": truth["predicted"]["profit"],
                            "realised_profit": truth["realised"]["profit"],
                            "predicted_fill": truth["predicted"]["fill_rate"],
                            "realised_fill": truth["realised"]["fill_rate"], "verdict": e["verdict"]})
    return out


def _setup(sys) -> dict:
    owner = sys.user("Owner")
    org, h = sys.org(owner, "E6 ledger (synthetic)")
    assert sys.job(h, sys.client.post("/api/v1/demo/abc-retail", headers=h))["status"] == "succeeded"
    assert sys.job(h, sys.client.post("/api/v1/reconciliation/runs", headers=h))["status"] == "succeeded"
    for sku in ("SKU-A", "SKU-C"):
        sys.client.post("/api/v1/decision-requests", headers=h,
                        json={"decision_type": "inventory_replenishment", "sku": sku})
    j = sys.job(h, sys.client.post("/api/v1/plans/optimize", headers=h,
                                   json={"horizon_days": 21, "demand_uplift": 1.0,
                                         "skus": ["SKU-A", "SKU-B", "SKU-C", "SKU-D"]}))
    pid = j["result"]["plan_id"]
    sys.job(h, sys.client.post(f"/api/v1/plans/{pid}/simulate", headers=h,
                               json={"scenarios": ["base", "late_collection"], "runs": 2}))
    fm = sys.user("Finance manager")
    sys.client.post(f"/api/v1/organizations/{org}/members", json={"email": fm["email"], "role": "finance_manager"},
                    headers=h)
    hf = {**fm["headers"], "X-Org-Id": org}
    d = sys.client.post("/api/v1/decisions", json={"plan_id": pid, "rationale": "E6"}, headers=h).json()
    r = sys.client.post(f"/api/v1/decisions/{d['id']}/approve", json={"acknowledge_warnings": True,
                                                                      "comment": "E6 approval"}, headers=hf)
    assert r.status_code == 200, r.text
    d = r.json()
    pos = [a for a in d["record"]["plan"]["actions"] if a["action"] == "place_purchase_order"][:3]
    for i, po in enumerate(pos):
        when = date.fromisoformat(po["date"]) + timedelta(days=i)
        r = sys.client.post(f"/api/v1/decisions/{d['id']}/execution", headers=h, json={
            "event_type": "order_placed", "action_seq": po["seq"], "event_date": when.isoformat(),
            "quantity": po["qty"], "amount": po["amount"]})
        assert r.status_code == 201, r.text
    first = pos[0]  # the first order arrives two days late and five units short: a third and fourth event
    r = sys.client.post(f"/api/v1/decisions/{d['id']}/execution", headers=h, json={
        "event_type": "order_received", "action_seq": first["seq"],
        "event_date": (date.fromisoformat(first["arrival_date"]) + timedelta(days=2)).isoformat(),
        "quantity": max(first["qty"] - 5, 1)})
    assert r.status_code == 201, r.text
    r = sys.client.post(f"/api/v1/decisions/{d['id']}/execution", headers=h, json={
        "event_type": "note", "event_date": first["arrival_date"], "note": "Supplier confirmed the short delivery"})
    assert r.status_code == 201, r.text
    return {"h": h, "decision": sys.client.get(f"/api/v1/decisions/{d['id']}", headers=h).json()}


def _leaves(obj, path=()):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _leaves(v, (*path, k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _leaves(v, (*path, i))
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        yield path


def _set(obj, path, value):
    for k in path[:-1]:
        obj = obj[k]
    obj[path[-1]] = value


def part_b(sys, trials: int) -> dict:
    s = _setup(sys)
    d, h = s["decision"], s["h"]
    did = uuid.UUID(d["id"])
    rec = d["record"]
    complete = {k: bool(rec.get(k)) for k in SECTIONS}
    # replay determinism through the API: the same request twice gives the same content hash
    hashes = []
    for _ in range(2):
        j = sys.job(h, sys.client.post(f"/api/v1/decisions/{d['id']}/outcomes", headers=h,
                                       json={"kind": "SIMULATED", "runs": 10, "seed": 5}))
        assert j["status"] == "succeeded", j
    outs = sys.client.get(f"/api/v1/decisions/{d['id']}/outcomes", headers=h).json()
    hashes = [o["content_hash"] for o in outs if o["kind"] == "SIMULATED"]

    rng = np.random.default_rng(606)
    leaves = list(_leaves(rec))
    plan_id = next(a["id"] for a in rec["artifacts"] if a["kind"] == "plan")
    run_id = next((a["id"] for a in rec["artifacts"] if a["kind"] == "scenario_run"), None)
    results = []
    n_events = len(d["execution_events"])
    assert n_events >= 3, n_events

    def attempt(kind, fn):
        with sys.factory() as db:
            fn(db)
            db.flush()
            db.expire_all()
            v = dar.verify(db, db.get(Decision, did))
            db.rollback()
        failed = [c["check"] for c in v["checks"] if not c["passed"]]
        results.append({"tamper": kind, "detected": not v["intact"], "failed_checks": failed})

    for _ in range(trials):  # change one numeric value anywhere in the stored record
        path = leaves[int(rng.integers(len(leaves)))]
        new = copy.deepcopy(rec)
        cur = new
        for k in path:
            cur = cur[k]
        _set(new, path, (cur or 0) + 1)
        attempt("record_value", lambda db, new=new: db.execute(update(Decision).where(Decision.id == did)
                                                               .values(record=new)))
    for _ in range(max(1, trials // 4)):
        def plan_edit(db):
            pl = db.get(Plan, uuid.UUID(plan_id))
            res = dict(pl.result)
            res["status"] = res.get("status", "") + "-edited"
            db.execute(update(Plan).where(Plan.id == pl.id).values(result=res))
        attempt("cited_plan", plan_edit)
        if run_id:
            def run_edit(db):
                sr = db.get(ScenarioRun, uuid.UUID(run_id))
                res = dict(sr.result)
                res["edited"] = True
                db.execute(update(ScenarioRun).where(ScenarioRun.id == sr.id).values(result=res))
            attempt("cited_stress_run", run_edit)
        attempt("approval_comment", lambda db: db.execute(update(Approval).where(
            Approval.decision_id == did, Approval.seq == 2).values(comment="rewritten")))
        attempt("approval_actor_role", lambda db: db.execute(update(Approval).where(
            Approval.decision_id == did, Approval.seq == 2).values(actor_role="owner")))
        attempt("execution_quantity", lambda db: db.execute(update(ExecutionEvent).where(
            ExecutionEvent.decision_id == did, ExecutionEvent.seq == 1).values(quantity=1)))
        attempt("execution_delete_middle", lambda db: db.execute(delete(ExecutionEvent).where(
            ExecutionEvent.decision_id == did, ExecutionEvent.seq == 2)))
        attempt("execution_delete_last", lambda db: db.execute(delete(ExecutionEvent).where(
            ExecutionEvent.decision_id == did, ExecutionEvent.seq == n_events)))
        attempt("approval_delete_last", lambda db: db.execute(delete(Approval).where(
            Approval.decision_id == did, Approval.seq == 2)))
        # residual threat: delete the newest entry AND move the anchor on the decision row back to match
        def truncate_and_reanchor(db):
            db.execute(delete(ExecutionEvent).where(ExecutionEvent.decision_id == did,
                                                    ExecutionEvent.seq == n_events))
            prev = db.scalar(select(ExecutionEvent.entry_hash).where(ExecutionEvent.decision_id == did,
                                                                     ExecutionEvent.seq == n_events - 1))
            db.execute(update(Decision).where(Decision.id == did).values(execution_head=prev,
                                                                         execution_count=n_events - 1))
        attempt("execution_delete_last_and_reanchor", truncate_and_reanchor)
    with sys.factory() as db:  # untouched control
        v = dar.verify(db, db.get(Decision, did))
    return {"complete": complete, "replay_hashes": hashes, "trials": results, "control_intact": v["intact"],
            "events": len(d["execution_events"]), "approvals": len(d["approvals"])}


def run(scale: str = "full", out_dir=None) -> dict:
    full = scale == "full"
    seeds = [61, 62, 63, 64, 65] if full else [61]
    reps = 10 if full else 2
    scenarios = ["base", "combined", "random_mix"] if full else ["base", "random_mix"]
    truth_runs = 400 if full else 40
    trials = 40 if full else 4
    ex = Experiment("E6", "Outcome verification",
                    "Does the decision ledger record and assess outcomes accurately?",
                    {"part_a": {"seeds": seeds, "replications": reps, "scenarios": scenarios,
                                "runs_per_estimate": 20, "truth_runs": truth_runs,
                                "decision": "NexusIQ recommended plan", "baseline": "B2 reorder point"},
                     "part_b": {"record_value_trials": trials,
                                "database": "temporary SQLite; tampering by direct SQL"}})
    a = part_a(seeds, reps, scenarios, truth_runs)
    with temp_system() as sys:
        b = part_b(sys, trials)
    ex.raw.update(part_a=a, part_b=b)

    rows = []
    for sc in scenarios:
        xs = [x for x in a if x["scenario"] == sc]
        rows.append([sc, len(xs), ci(summary([x["true_diff"] for x in xs]), 0),
                     ci(summary([x["abs_error"] for x in xs]), 0), ci(rate([x["covers"] for x in xs]), 0, pct=True),
                     ci(rate([x["sign_ok"] for x in xs]), 0, pct=True), ci(summary([x["ci_width"] for x in xs]), 0)])
    ex.table("Policy-value estimate (decision − baseline profit) from 20-run C5 evaluations",
             ["Scenario", "Estimates", "'True' difference (400 runs)", "Abs. error", "95 % CI covers truth",
              "Sign correct", "CI width"], rows,
             "The truth is itself a 400-run estimate, so coverage below 95 % can partly reflect its own noise. Where "
             "both policies serve all demand the difference is nearly deterministic and the interval is very narrow.")

    rows = []
    for sc in scenarios:
        xs = [x for x in a if x["scenario"] == sc and x["rep"] == 0]
        rows.append([sc, len(xs),
                     ci(summary([(x["realised_profit"] - x["predicted_profit"]) / abs(x["predicted_profit"])
                                 for x in xs]), 1, pct=True),
                     ci(summary([x["realised_fill"] - x["predicted_fill"] for x in xs]), 1, pct=True)])
    ex.table("Prediction error of the plan (deterministic prediction vs 400-run mean)",
             ["Scenario", "Worlds", "Profit error (relative)", "Fill-rate error (points)"], rows)

    kinds = sorted({t["tamper"] for t in b["trials"]})
    rows = [[k, sum(1 for t in b["trials"] if t["tamper"] == k),
             ci(rate([t["detected"] for t in b["trials"] if t["tamper"] == k]), 0, pct=True),
             ", ".join(sorted({c for t in b["trials"] if t["tamper"] == k for c in t["failed_checks"]})) or "—"]
            for k in kinds]
    ex.table("Tampering by direct SQL: detection by DAR verification",
             ["Tampering", "Trials", "Detected", "Failing check"], rows,
             "Without decision provenance (ablation) there is no hash to check, so detection is zero by construction.")

    ex.table("Record completeness and replay determinism",
             ["Property", "Result"],
             [[f"section '{k}' present", "yes" if v else "NO"] for k, v in b["complete"].items()]
             + [["identical outcome hashes for an identical replay request",
                 f"{len(set(b['replay_hashes']))} distinct hash(es) over {len(b['replay_hashes'])} runs"],
                ["untouched record verifies", "yes" if b["control_intact"] else "NO"]])

    cov = rate([x["covers"] for x in a])
    TAIL = ("execution_delete_last", "approval_delete_last")
    RESIDUAL = ("execution_delete_last_and_reanchor",)
    tail = [t["detected"] for t in b["trials"] if t["tamper"] in TAIL]
    resid = [t["detected"] for t in b["trials"] if t["tamper"] in RESIDUAL]
    other = [t["detected"] for t in b["trials"] if t["tamper"] not in TAIL + RESIDUAL]
    ex.findings += [
        f"The C5 20-run interval covered the 400-run difference in {cov['k']}/{cov['n']} estimates.",
        f"Tampering detected in {sum(other)}/{len(other)} edits of the record, cited artifacts or trail entries.",
        f"Deleting the newest trail entry was detected in {sum(tail)}/{len(tail)} trials, through the chain anchor "
        "(head hash and length) kept on the decision row. Before the anchor was added (first M8 run) this was 0/20.",
        f"Deleting the newest entry and also moving the anchor back to match was detected in "
        f"{sum(resid)}/{len(resid)} trials: an attacker who can rewrite both tables consistently is not caught "
        "inside the database. Only a copy of the anchor held outside it (for example an exported DAR) would show it.",
    ]
    ex.limitations += [
        "Outcomes are simulated on synthetic worlds; observed outcomes on real data cannot be scored against a "
        "known truth.",
        "Tampering is simulated inside one database; an attacker who can also rewrite hashes consistently is out "
        "of scope without an external anchor.",
    ]
    return ex.finish(out_dir)

"""C5 Decision Assurance Records: create, approve / reject / modify, record execution, evaluate outcomes."""

import time
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.api.deps import DbSession, OrgContext, require
from app.core.errors import AppError, not_found
from app.core.rbac import Permission, has_permission
from app.db.session import get_session_factory
from app.models import (
    Approval,
    Decision,
    ExecutionEvent,
    Job,
    ModelRun,
    Organization,
    OutcomeEvaluation,
    Plan,
    ScenarioRun,
    User,
)
from app.schemas.data import JobOut
from app.schemas.decision import (
    ApprovalOut,
    ApproveIn,
    CommentIn,
    DecisionDetailOut,
    DecisionIn,
    DecisionOut,
    ExecutionIn,
    ExecutionOut,
    ModifyIn,
    OutcomeIn,
    OutcomeOut,
)
from app.schemas.identity import Page
from app.services import audit
from app.services.c1.state import current_fingerprint, load_state
from app.services.decisions import execution as exe
from app.services.decisions import gates as gt
from app.services.decisions import outcomes as oc
from app.services.decisions import record as dar
from app.services.ingestion import service as jobs
from app.services.planner import engine as c4

router = APIRouter(tags=["decisions"])
Reader = Annotated[OrgContext, Depends(require(Permission.DECISION_READ))]
Creator = Annotated[OrgContext, Depends(require(Permission.DECISION_CREATE))]
Approver = Annotated[OrgContext, Depends(require(Permission.DECISION_APPROVE))]
Factory = Annotated[sessionmaker, Depends(get_session_factory)]


def ref(d: Decision) -> str:
    return f"DAR-{d.number:04d}" + (f" r{d.revision}" if d.revision > 1 else "")


def _get(db: Session, ctx: OrgContext, decision_id: uuid.UUID) -> Decision:
    d = db.scalar(select(Decision).options(selectinload(Decision.approvals), selectinload(Decision.execution_events),
                                           selectinload(Decision.outcomes)).where(Decision.id == decision_id))
    if d is None or d.organization_id != ctx.org_id:
        raise not_found("Decision")
    return d


def _summary(d: Decision, fp: str) -> dict:
    m = d.record.get("plan", {}).get("metrics", {})
    return {"ref": ref(d), "stale": d.data_fingerprint is not None and d.data_fingerprint != fp,
            "purchase_spend": m.get("purchase_spend"), "order_lines": m.get("order_lines"),
            "feasible": d.record.get("plan", {}).get("feasible")}


def _names(db: Session, ids) -> dict:
    ids = {i for i in ids if i}
    return {u.id: u.full_name for u in db.scalars(select(User).where(User.id.in_(ids))).all()} if ids else {}


def _detail(db: Session, ctx: OrgContext, d: Decision) -> DecisionDetailOut:
    fp = current_fingerprint(db, ctx.org_id)
    names = _names(db, [a.actor_user_id for a in d.approvals])
    out = DecisionDetailOut.model_validate(d).model_copy(update={
        **_summary(d, fp),
        "approvals": [ApprovalOut.model_validate(a).model_copy(update={"actor_name": names.get(a.actor_user_id)})
                      for a in d.approvals],
        "children": list(db.scalars(select(Decision.id).where(Decision.parent_id == d.id)).all())})
    plan = db.get(Plan, d.plan_id)
    leads = {it["sku"]: it["lead"] for it in plan.problem["items"]}
    ex = exe.executed_orders(d.record, list(d.execution_events), leads)
    out = out.model_copy(update={"executed": {"status": ex["status"], "events_recorded": ex["events_recorded"]}})
    if d.status == "pending_approval" and has_permission(ctx.role, Permission.DECISION_APPROVE):
        g = gt.evaluate(db, d, ctx.user, dar.verify(db, d))
        s = gt.summary(g)
        out = out.model_copy(update={"gates": g, "gate_summary": s, "can_approve": s["can_approve"]})
    return out


def _approval(db: Session, d: Decision, action: str, ctx: OrgContext, comment: str | None,
              gates: list[dict] | None = None) -> Approval:
    prev = d.approvals[-1].entry_hash if d.approvals else None
    a = Approval(organization_id=d.organization_id, decision_id=d.id, seq=len(d.approvals) + 1, action=action,
                 actor_user_id=ctx.user.id, actor_role=ctx.role, comment=comment, gates=gates or [],
                 record_hash=d.record_hash, prev_hash=prev, entry_hash="", created_at=datetime.now(UTC))
    a.entry_hash = dar.entry_hash(prev, dar.approval_content(a))
    d.approvals.append(a)
    dar.anchor(d, "approval", a)
    return a


def _create(db: Session, ctx: OrgContext, plan: Plan, key: str, run: ScenarioRun | None, title: str,
            rationale: str | None, orders: list[dict] | None, parent: Decision | None) -> Decision:
    alt, mods = dar.chosen_alternative(plan, key, orders)
    if parent is not None:  # a revision keeps the changes made in earlier revisions
        mods = dar.diff_orders(next(a for a in plan.result["alternatives"] if a["key"] == key)["orders"],
                               alt["orders"])
    number = parent.number if parent else (db.scalar(select(func.max(Decision.number)).where(
        Decision.organization_id == ctx.org_id)) or 0) + 1
    revision = parent.revision + 1 if parent else 1
    now = datetime.now(UTC)
    org = db.get(Organization, ctx.org_id)
    record = c4.clean(dar.compose(
        db, org_id=ctx.org_id, number=number, revision=revision, parent_id=parent.id if parent else None,
        title=title, rationale=rationale, plan=plan, alt=alt, modifications=mods, run=run,
        snapshots=dar.evidence_for_plan(db, ctx.org_id, plan), user=ctx.user, created_at=now,
        currency=org.base_currency))
    d = Decision(organization_id=ctx.org_id, number=number, revision=revision,
                 parent_id=parent.id if parent else None, decision_type="inventory_replenishment", title=title,
                 rationale=rationale, plan_id=plan.id, alternative_key=key,
                 scenario_run_id=run.id if run else None, intervention_id=plan.intervention_id,
                 data_fingerprint=plan.data_fingerprint, is_synthetic=plan.is_synthetic, record=record,
                 record_hash=dar.canonical_hash(record), created_by=ctx.user.id, created_at=now)
    db.add(d)
    db.flush()
    _approval(db, d, "submitted", ctx, rationale)
    return d


@router.post("/decisions", response_model=DecisionDetailOut, status_code=status.HTTP_201_CREATED)
def create_decision(body: DecisionIn, db: DbSession, ctx: Creator):
    plan = db.get(Plan, body.plan_id)
    if plan is None or plan.organization_id != ctx.org_id:
        raise not_found("Plan")
    if plan.status != "succeeded" or not plan.result:
        raise AppError(409, "plan_not_ready", "The plan has not finished successfully")
    key = body.alternative or plan.recommended
    if key is None:
        raise AppError(422, "no_recommendation", "The plan has no feasible alternative; choose one explicitly")
    if key not in {a["key"] for a in plan.result["alternatives"]}:
        raise AppError(422, "unknown_alternative", f"No alternative '{key}' in this plan")
    if body.scenario_run_id:
        run = db.get(ScenarioRun, body.scenario_run_id)
        if run is None or run.plan_id != plan.id or run.status != "succeeded":
            raise AppError(422, "unknown_scenario_run", "No finished stress test with that id for this plan")
        if run.alternative_key != key:
            raise AppError(422, "scenario_run_mismatch", f"That stress test is of '{run.alternative_key}', not '{key}'")
    else:
        run = db.scalar(select(ScenarioRun).where(ScenarioRun.plan_id == plan.id, ScenarioRun.alternative_key == key,
                                                  ScenarioRun.status == "succeeded")
                        .order_by(ScenarioRun.created_at.desc()).limit(1))
    title = body.title or f"Replenishment plan from {plan.result['inputs']['start']} ({key.replace('_', ' ')})"
    d = _create(db, ctx, plan, key, run, title, body.rationale, None, None)
    audit.record(db, action="decision.created", organization_id=ctx.org_id, actor_user_id=ctx.user.id,
                 target_type="decision", target_id=d.id,
                 details={"ref": ref(d), "plan_id": str(plan.id), "alternative": key, "record_hash": d.record_hash},
                 trace_id=ctx.trace_id)
    db.commit()
    return _detail(db, ctx, _get(db, ctx, d.id))


@router.get("/decisions", response_model=Page[DecisionOut])
def list_decisions(db: DbSession, ctx: Reader, status_: Annotated[str | None, Query(alias="status")] = None,
                   limit: Annotated[int, Query(ge=1, le=200)] = 50, offset: Annotated[int, Query(ge=0)] = 0):
    base = select(Decision).where(Decision.organization_id == ctx.org_id)
    if status_:
        base = base.where(Decision.status.in_(status_.split(",")))
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    rows = db.scalars(base.order_by(Decision.number.desc(), Decision.revision.desc()).limit(limit)
                      .offset(offset)).all()
    fp = current_fingerprint(db, ctx.org_id)
    return Page[DecisionOut](items=[DecisionOut.model_validate(d).model_copy(update=_summary(d, fp)) for d in rows],
                             total=total, limit=limit, offset=offset)


@router.get("/decisions/{decision_id}", response_model=DecisionDetailOut)
def get_decision(decision_id: uuid.UUID, db: DbSession, ctx: Reader):
    return _detail(db, ctx, _get(db, ctx, decision_id))


@router.get("/decisions/{decision_id}/assurance")
def assurance(decision_id: uuid.UUID, db: DbSession, ctx: Reader):
    """The Decision Assurance Record with an integrity verification of the record, its artifacts and its trails."""
    d = _get(db, ctx, decision_id)
    return {"id": str(d.id), "ref": ref(d), "status": d.status, "record": d.record, "record_hash": d.record_hash,
            "verification": dar.verify(db, d)}


def _require_status(d: Decision, *allowed: str) -> None:
    if d.status not in allowed:
        raise AppError(409, "invalid_status", f"The decision is {d.status.replace('_', ' ')}",
                       {"status": d.status, "allowed": list(allowed)})


@router.post("/decisions/{decision_id}/approve", response_model=DecisionDetailOut)
def approve(decision_id: uuid.UUID, body: ApproveIn, db: DbSession, ctx: Approver):
    d = _get(db, ctx, decision_id)
    _require_status(d, "pending_approval")
    g = gt.evaluate(db, d, ctx.user, dar.verify(db, d))
    s = gt.summary(g)
    if not s["can_approve"]:
        raise AppError(409, "approval_blocked", "Approval is blocked: " + ", ".join(s["blocking"]),
                       {"gates": g})
    if s["needs_acknowledgement"] and not body.acknowledge_warnings:
        raise AppError(409, "acknowledgement_required", "Acknowledge the warnings to approve: "
                       + ", ".join(s["warnings"]), {"gates": g})
    _approval(db, d, "approved", ctx, body.comment, g)
    d.status, d.decided_at = "approved", datetime.now(UTC)
    audit.record(db, action="decision.approved", organization_id=ctx.org_id, actor_user_id=ctx.user.id,
                 target_type="decision", target_id=d.id,
                 details={"ref": ref(d), "warnings_acknowledged": s["warnings"], "record_hash": d.record_hash},
                 trace_id=ctx.trace_id)
    db.commit()
    return _detail(db, ctx, _get(db, ctx, d.id))


@router.post("/decisions/{decision_id}/reject", response_model=DecisionDetailOut)
def reject(decision_id: uuid.UUID, body: CommentIn, db: DbSession, ctx: Approver):
    d = _get(db, ctx, decision_id)
    _require_status(d, "pending_approval")
    _approval(db, d, "rejected", ctx, body.comment)
    d.status, d.decided_at = "rejected", datetime.now(UTC)
    audit.record(db, action="decision.rejected", organization_id=ctx.org_id, actor_user_id=ctx.user.id,
                 target_type="decision", target_id=d.id, details={"ref": ref(d)}, trace_id=ctx.trace_id)
    db.commit()
    return _detail(db, ctx, _get(db, ctx, d.id))


@router.post("/decisions/{decision_id}/modify", response_model=DecisionDetailOut,
             status_code=status.HTTP_201_CREATED)
def modify(decision_id: uuid.UUID, body: ModifyIn, db: DbSession, ctx: Approver):
    """Change the order lines. The decision is not edited: a new revision is created and re-checked by the
    independent evaluator, and this one is marked superseded."""
    d = _get(db, ctx, decision_id)
    _require_status(d, "pending_approval")
    plan = db.get(Plan, d.plan_id)
    items = {it["sku"]: it for it in plan.problem["items"]}
    H = plan.problem["horizon"]
    orders = []
    for o in body.orders:
        if o.sku not in items:
            raise AppError(422, "unknown_sku", f"{o.sku} is not in the plan")
        if o.day + items[o.sku]["lead"] > H - 1:
            raise AppError(422, "arrives_after_horizon", f"An order for {o.sku} on day {o.day} arrives after the "
                           f"plan horizon (lead time {items[o.sku]['lead']} days)")
        if o.qty > 0:
            orders.append({"sku": o.sku, "day": o.day, "qty": o.qty})
    merged: dict = {}
    for o in orders:
        merged[(o["sku"], o["day"])] = merged.get((o["sku"], o["day"]), 0) + o["qty"]
    orders = [{"sku": k[0], "day": k[1], "qty": q} for k, q in sorted(merged.items(), key=lambda x: (x[0][1], x[0][0]))]
    if orders == sorted(d.record["plan"]["orders"], key=lambda o: (o["day"], o["sku"])):
        raise AppError(422, "no_change", "The orders are unchanged")
    run = db.get(ScenarioRun, d.scenario_run_id) if d.scenario_run_id else None
    new = _create(db, ctx, plan, d.alternative_key, run, d.title, body.comment, orders, d)
    _approval(db, d, "modified", ctx, body.comment)
    d.status, d.decided_at = "superseded", datetime.now(UTC)
    audit.record(db, action="decision.modified", organization_id=ctx.org_id, actor_user_id=ctx.user.id,
                 target_type="decision", target_id=d.id,
                 details={"ref": ref(d), "new_revision": str(new.id), "feasible": new.record["plan"]["feasible"],
                          "changes": len(new.record["plan"]["modifications"])}, trace_id=ctx.trace_id)
    db.commit()
    return _detail(db, ctx, _get(db, ctx, new.id))


@router.post("/decisions/{decision_id}/execution", response_model=ExecutionOut,
             status_code=status.HTTP_201_CREATED)
def record_execution(decision_id: uuid.UUID, body: ExecutionIn, db: DbSession, ctx: Creator):
    d = _get(db, ctx, decision_id)
    _require_status(d, "approved", "executing")
    events = list(d.execution_events)
    act = exe.validate(d.record, events, body.event_type, body.action_seq, body.event_date, body.quantity)
    before = sum(e.quantity or 0 for e in events if e.action_seq == body.action_seq
                 and e.event_type == "order_received")
    dev = exe.deviation(act, body.event_type, body.event_date, body.quantity, body.amount, before)
    prev = events[-1].entry_hash if events else None
    e = ExecutionEvent(organization_id=ctx.org_id, decision_id=d.id, seq=len(events) + 1,
                       event_type=body.event_type, action_seq=body.action_seq if act else None,
                       sku=act.get("sku") if act else None, event_date=body.event_date, quantity=body.quantity,
                       amount=body.amount, deviation=dev, note=body.note, actor_user_id=ctx.user.id, prev_hash=prev,
                       entry_hash="", created_at=datetime.now(UTC))
    e.entry_hash = dar.entry_hash(prev, dar.execution_content(e))
    d.execution_events.append(e)
    dar.anchor(d, "execution", e)
    d.status = "executing"
    audit.record(db, action="decision.execution_recorded", organization_id=ctx.org_id, actor_user_id=ctx.user.id,
                 target_type="decision", target_id=d.id,
                 details={"ref": ref(d), "event": body.event_type, "action_seq": body.action_seq, "deviation": dev},
                 trace_id=ctx.trace_id)
    db.commit()
    return ExecutionOut.model_validate(e)


@router.post("/decisions/{decision_id}/close", response_model=DecisionDetailOut)
def close(decision_id: uuid.UUID, body: CommentIn, db: DbSession, ctx: Approver):
    d = _get(db, ctx, decision_id)
    _require_status(d, "approved", "executing")
    _approval(db, d, "closed", ctx, body.comment)
    d.status, d.closed_at = "closed", datetime.now(UTC)
    audit.record(db, action="decision.closed", organization_id=ctx.org_id, actor_user_id=ctx.user.id,
                 target_type="decision", target_id=d.id, details={"ref": ref(d)}, trace_id=ctx.trace_id)
    db.commit()
    return _detail(db, ctx, _get(db, ctx, d.id))


def _error(e: Exception) -> str:
    return f"{e.code}: {e.message}" if isinstance(e, AppError) else f"internal_error: {type(e).__name__}"


@router.post("/decisions/{decision_id}/outcomes", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
def evaluate_outcome(decision_id: uuid.UUID, body: OutcomeIn, db: DbSession, ctx: Creator, tasks: BackgroundTasks,
                     factory: Factory):
    d = _get(db, ctx, decision_id)
    _require_status(d, "approved", "executing", "closed")
    ev = OutcomeEvaluation(organization_id=ctx.org_id, decision_id=d.id, kind=body.kind,
                           params=body.model_dump(mode="json"), created_by=ctx.user.id)
    db.add(ev)
    db.flush()
    job = jobs.create_job(db, ctx.org_id, ctx.user.id, "c5_outcome", {"decision_id": str(d.id),
                                                                       "outcome_id": str(ev.id)})
    db.commit()
    eid, did, user_id, trace = ev.id, d.id, ctx.user.id, ctx.trace_id

    def work(s: Session, j: Job, org: Organization):
        o = s.get(OutcomeEvaluation, eid)
        o.status = "running"
        s.commit()
        t0 = time.perf_counter()
        try:
            dec = s.get(Decision, did)
            plan = s.get(Plan, dec.plan_id)
            p = c4.problem_from_dict(plan.problem)
            ex = exe.executed_orders(dec.record, list(dec.execution_events), {it.sku: it.lead for it in p.items})
            if body.kind == "SIMULATED":
                content = oc.simulated(p, dec.record, ex, scenario=body.scenario, runs=body.runs, seed=body.seed)
            else:
                content = oc.observed(p, dec.record, ex, oc.load_observations(load_state(s, org), p, plan.created_at))
            content = c4.clean(content)
        except Exception as e:
            s.rollback()
            o = s.get(OutcomeEvaluation, eid)
            o.status, o.finished_at, o.error = "failed", datetime.now(UTC), _error(e)
            s.commit()
            raise
        seconds = round(time.perf_counter() - t0, 2)
        o = s.get(OutcomeEvaluation, eid)
        # the hash covers the deterministic result only, so an identical replay request gives an identical hash;
        # the runtime is stored next to it for information
        digest = c4.content_hash(content)
        content["seconds"] = seconds
        o.result, o.content_hash, o.verdict = content, digest, content["verdict"]
        o.status, o.finished_at = "succeeded", datetime.now(UTC)
        s.add(ModelRun(organization_id=org.id, kind="c5_outcome", model_version=oc.ENGINE_VERSION,
                       params={**o.params, "decision_id": str(did)}, software=c4.software(), seconds=seconds))
        audit.record(s, action="decision.outcome_evaluated", organization_id=org.id, actor_user_id=user_id,
                     target_type="decision", target_id=did,
                     details={"outcome_id": str(eid), "kind": o.kind, "verdict": o.verdict,
                              "content_hash": o.content_hash}, trace_id=trace)
        s.flush()
        return {"decision_id": str(did), "outcome_id": str(eid), "verdict": o.verdict}

    tasks.add_task(jobs.run_job, factory, job.id, work)
    return job


@router.get("/decisions/{decision_id}/outcomes", response_model=list[OutcomeOut])
def list_outcomes(decision_id: uuid.UUID, db: DbSession, ctx: Reader):
    return [OutcomeOut.model_validate(o) for o in _get(db, ctx, decision_id).outcomes]

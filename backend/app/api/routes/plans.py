"""C4 Planner & Scenario Simulator: liquidity-constrained replenishment plans, stress tests and replanning."""

import time
import uuid
from datetime import UTC, date, datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.api.deps import DbSession, OrgContext, require
from app.core.errors import AppError, not_found
from app.core.rbac import Permission
from app.db.session import get_session_factory
from app.models import Job, ModelRun, Organization, Plan, PlanAction, PlanAlternative, ScenarioRun
from app.schemas.data import JobOut
from app.schemas.identity import Page
from app.schemas.plan import OptimizeIn, PlanDetailOut, PlanOut, SimulateIn
from app.services import audit
from app.services.c1.state import current_fingerprint
from app.services.ingestion import service as jobs
from app.services.planner import engine
from app.services.planner import problem as pb
from app.services.planner.simulate import SCENARIOS

router = APIRouter(tags=["plans"])
Reader = Annotated[OrgContext, Depends(require(Permission.DECISION_READ))]
Creator = Annotated[OrgContext, Depends(require(Permission.DECISION_CREATE))]
Factory = Annotated[sessionmaker, Depends(get_session_factory)]


def _settings(body: OptimizeIn, org: Organization) -> pb.Settings:
    oc = body.order_cost if body.order_cost is not None else pb.default_order_cost(org.base_currency)
    return pb.Settings(service_level=body.service_level, cash_buffer=body.cash_buffer, budget=body.budget,
                       order_cost=oc, holding_rate=body.holding_rate,
                       shortage_penalty=body.shortage_penalty, cover_days=body.cover_days)


def _build(db: Session, org: Organization, body: OptimizeIn) -> pb.Problem:
    return pb.build(db, org, horizon=body.horizon_days, skus=body.skus, demand_uplift=body.demand_uplift,
                    sku_uplift=body.sku_uplift, min_cash=body.min_cash, intervention_id=body.intervention_id)


def _out(p: Plan, fp: str, detail: bool = False, job_id: uuid.UUID | None = None):
    stale = p.data_fingerprint is not None and p.data_fingerprint != fp
    if detail:
        return PlanDetailOut.model_validate(p).model_copy(update={"stale": stale, "job_id": job_id})
    return PlanOut.model_validate(p).model_copy(update={"stale": stale})


def _error(e: Exception) -> str:
    return f"{e.code}: {e.message}" if isinstance(e, AppError) else f"internal_error: {type(e).__name__}"


@router.get("/plans/options")
def options(ctx: Reader):
    """Scenario presets and plan alternatives the planner offers."""
    return {"scenarios": [{"key": k, "name": s.name} for k, s in SCENARIOS.items()],
            "default_scenarios": engine.DEFAULT_SCENARIOS, "alternatives": engine.ALTERNATIVES}


@router.get("/plans/inputs")
def inputs(db: DbSession, ctx: Reader, horizon_days: Annotated[int, Query(ge=14, le=56)] = 42,
           demand_uplift: Annotated[float, Query(ge=-0.9, le=3)] = 0.0,
           min_cash: Annotated[float | None, Query(ge=0)] = None):
    """The planning inputs derived from committed data, with provenance (not saved)."""
    org = db.get(Organization, ctx.org_id)
    body = OptimizeIn(horizon_days=horizon_days, demand_uplift=demand_uplift, min_cash=min_cash)
    p = _build(db, org, body)
    return {**engine.inputs_summary(p, _settings(body, org)), "assumptions": p.assumptions, "warnings": p.warnings,
            "excluded": p.excluded, "is_synthetic": p.is_synthetic}


@router.post("/plans/optimize", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
def optimize(body: OptimizeIn, db: DbSession, ctx: Creator, tasks: BackgroundTasks, factory: Factory):
    plan = Plan(organization_id=ctx.org_id, params=body.model_dump(mode="json"), created_by=ctx.user.id,
                intervention_id=body.intervention_id, data_fingerprint=current_fingerprint(db, ctx.org_id))
    db.add(plan)
    db.flush()
    job = jobs.create_job(db, ctx.org_id, ctx.user.id, "c4_optimize", {"plan_id": str(plan.id)})
    db.commit()
    pid, user_id, trace = plan.id, ctx.user.id, ctx.trace_id

    def work(s: Session, j: Job, org: Organization):
        pl = s.get(Plan, pid)
        pl.status = "running"
        s.commit()
        t0 = time.perf_counter()
        try:
            prob = _build(s, org, body)
            content = engine.clean(engine.optimize(prob, _settings(body, org)))
        except Exception as e:
            s.rollback()
            pl = s.get(Plan, pid)
            pl.status, pl.finished_at, pl.error = "failed", datetime.now(UTC), _error(e)
            s.commit()
            raise
        seconds = round(time.perf_counter() - t0, 2)
        pl = s.get(Plan, pid)
        pl.problem = engine.clean(engine.problem_to_dict(prob))
        pl.is_synthetic = prob.is_synthetic
        content["seconds"] = seconds
        pl.result = content
        pl.content_hash = engine.content_hash({"problem": pl.problem, "result": content})
        pl.outcome, pl.recommended, pl.fallback = content["status"], content["recommended"], content["fallback"]
        pl.status, pl.finished_at = "succeeded", datetime.now(UTC)
        for seq, a in enumerate(content["alternatives"]):
            alt = PlanAlternative(
                plan_id=pid, organization_id=org.id, seq=seq, key=a["key"], kind=a["kind"], feasible=a["feasible"],
                recommended=a["recommended"], fallback=a["fallback"], objective=a["metrics"]["objective"],
                purchase_spend=a["metrics"]["purchase_spend"], lowest_cash=a["metrics"]["lowest_cash"],
                fill_rate=a["metrics"]["fill_rate"], settings=a["settings"], constraint_results=a["checks"])
            for act in a["actions"]:
                alt.actions.append(PlanAction(
                    organization_id=org.id, seq=act["seq"], action=act["action"],
                    action_date=date.fromisoformat(act["date"]) if act["date"] else None, sku=act.get("sku"),
                    supplier_code=act.get("supplier"), quantity=act.get("qty"), amount=act.get("amount"),
                    details={k: v for k, v in act.items() if k not in {"seq", "action", "date", "sku", "supplier",
                                                                        "qty", "amount"}}))
            s.add(alt)
        s.add(ModelRun(organization_id=org.id, kind="c4_optimize", model_version=engine.ENGINE_VERSION,
                       params=pl.params, software=engine.software(), seconds=seconds))
        audit.record(s, action="plan.optimized", organization_id=org.id, actor_user_id=user_id, target_type="plan",
                     target_id=pid, details={"outcome": pl.outcome, "recommended": pl.recommended,
                                             "content_hash": pl.content_hash}, trace_id=trace)
        s.flush()
        return {"plan_id": str(pid), "outcome": pl.outcome}

    tasks.add_task(jobs.run_job, factory, job.id, work)
    return job


@router.post("/plans/{plan_id}/simulate", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
def simulate(plan_id: uuid.UUID, body: SimulateIn, db: DbSession, ctx: Creator, tasks: BackgroundTasks,
             factory: Factory):
    plan = db.get(Plan, plan_id)
    if plan is None or plan.organization_id != ctx.org_id:
        raise not_found("Plan")
    if plan.status != "succeeded" or not plan.result:
        raise AppError(409, "plan_not_ready", "The plan has not finished successfully")
    key = body.alternative or plan.recommended or "balanced"
    alt = next((a for a in plan.result["alternatives"] if a["key"] == key), None)
    if alt is None:
        raise AppError(422, "unknown_alternative", f"No alternative '{key}' in this plan")
    run = ScenarioRun(plan_id=plan.id, organization_id=ctx.org_id, alternative_key=key,
                      params=body.model_dump(mode="json"), created_by=ctx.user.id)
    db.add(run)
    db.flush()
    job = jobs.create_job(db, ctx.org_id, ctx.user.id, "c4_simulate", {"plan_id": str(plan.id),
                                                                       "scenario_run_id": str(run.id)})
    db.commit()
    rid, pid, user_id, trace = run.id, plan.id, ctx.user.id, ctx.trace_id

    def work(s: Session, j: Job, org: Organization):
        r = s.get(ScenarioRun, rid)
        r.status = "running"
        s.commit()
        t0 = time.perf_counter()
        try:
            pl = s.get(Plan, pid)
            prob = engine.problem_from_dict(pl.problem)
            content = engine.clean(engine.stress(prob, alt, list(body.scenarios), runs=body.runs, seed=body.seed,
                                                 replan=body.replan))
        except Exception as e:
            s.rollback()
            r = s.get(ScenarioRun, rid)
            r.status, r.finished_at, r.error = "failed", datetime.now(UTC), _error(e)
            s.commit()
            raise
        r = s.get(ScenarioRun, rid)
        r.result, r.content_hash = content, engine.content_hash(content)
        r.seconds = round(time.perf_counter() - t0, 2)
        r.status, r.finished_at = "succeeded", datetime.now(UTC)
        s.add(ModelRun(organization_id=org.id, kind="c4_simulate", model_version=engine.ENGINE_VERSION,
                       params={**r.params, "plan_id": str(pid)}, software=engine.software(), seconds=r.seconds))
        audit.record(s, action="plan.simulated", organization_id=org.id, actor_user_id=user_id, target_type="plan",
                     target_id=pid, details={"scenario_run_id": str(rid), "alternative": key,
                                             "scenarios": list(body.scenarios), "content_hash": r.content_hash},
                     trace_id=trace)
        s.flush()
        return {"plan_id": str(pid), "scenario_run_id": str(rid)}

    tasks.add_task(jobs.run_job, factory, job.id, work)
    return job


@router.get("/plans", response_model=Page[PlanOut])
def list_plans(db: DbSession, ctx: Reader, limit: Annotated[int, Query(ge=1, le=100)] = 20,
               offset: Annotated[int, Query(ge=0)] = 0):
    base = select(Plan).where(Plan.organization_id == ctx.org_id)
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    items = db.scalars(base.order_by(Plan.created_at.desc()).limit(limit).offset(offset)).all()
    fp = current_fingerprint(db, ctx.org_id)
    return Page[PlanOut](items=[_out(p, fp) for p in items], total=total, limit=limit, offset=offset)


@router.get("/plans/{plan_id}", response_model=PlanDetailOut)
def get_plan(plan_id: uuid.UUID, db: DbSession, ctx: Reader):
    p = db.scalar(select(Plan).options(selectinload(Plan.scenario_runs)).where(Plan.id == plan_id))
    if p is None or p.organization_id != ctx.org_id:
        raise not_found("Plan")
    job = db.scalar(select(Job.id).where(Job.organization_id == ctx.org_id, Job.kind == "c4_optimize",
                                         Job.params["plan_id"].as_string() == str(p.id)))
    return _out(p, current_fingerprint(db, ctx.org_id), detail=True, job_id=job)

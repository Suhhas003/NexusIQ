"""C3 Intervention Workbench: causal and spillover effects of a promotional price cut."""

import time
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.api.deps import DbSession, OrgContext, require
from app.core.errors import AppError, not_found
from app.core.rbac import Permission
from app.db.session import get_session_factory
from app.models import Intervention, InterventionEstimate, Job, ModelRun, Organization
from app.schemas.data import JobOut
from app.schemas.identity import Page
from app.schemas.intervention import BenchmarkIn, EstimateIn, InterventionDetailOut, InterventionOut
from app.services import audit
from app.services.c1.state import current_fingerprint, load_state
from app.services.causal import engine
from app.services.causal import panel as pnl
from app.services.causal.scm import SCM_VERSION
from app.services.ingestion import service as jobs

router = APIRouter(tags=["interventions"])
Reader = Annotated[OrgContext, Depends(require(Permission.DECISION_READ))]
Creator = Annotated[OrgContext, Depends(require(Permission.DECISION_CREATE))]
Factory = Annotated[sessionmaker, Depends(get_session_factory)]


def _out(i: Intervention, fp: str, detail: bool = False, job_id: uuid.UUID | None = None):
    stale = i.source == "org_data" and i.data_fingerprint is not None and i.data_fingerprint != fp
    if detail:
        return InterventionDetailOut.model_validate(i).model_copy(update={"stale": stale, "job_id": job_id})
    return InterventionOut.model_validate(i).model_copy(update={"stale": stale})


def _store(db: Session, i: Intervention, content: dict, kind: str, params: dict, seconds: float) -> None:
    content = engine.clean(content)
    i.result = content
    i.label = content.get("label")
    i.content_hash = engine.content_hash(content)
    i.status, i.finished_at = "succeeded", datetime.now(UTC)
    for seq, r in enumerate(content.get("estimates", [])):
        db.add(InterventionEstimate(
            intervention_id=i.id, organization_id=i.organization_id, seq=seq, role=r["role"], sku=r.get("sku"),
            estimator=r["estimator"], ate=r.get("ate"), ci_low=r.get("ci_low"), ci_high=r.get("ci_high"),
            baseline=r.get("baseline"), true_ate=r.get("true_ate"), n=r["n"], n_treated=r["n_treated"],
            refutations=r.get("refutations") or [], note=r.get("note") or r.get("method")))
    db.add(ModelRun(organization_id=i.organization_id, intervention_id=i.id, kind=kind,
                    model_version=f"{engine.ENGINE_VERSION}/{SCM_VERSION}" if kind == "c3_benchmark"
                    else engine.ENGINE_VERSION, params=params, software=engine.software(), seconds=seconds))


def _launch(db: Session, ctx: OrgContext, tasks: BackgroundTasks, factory: sessionmaker, i: Intervention,
            kind: str, work_fn) -> Job:
    db.add(i)
    db.flush()
    job = jobs.create_job(db, ctx.org_id, ctx.user.id, kind, {"intervention_id": str(i.id)})
    db.commit()
    iid, user_id, trace = i.id, ctx.user.id, ctx.trace_id

    def work(s: Session, j: Job, org: Organization):
        it = s.get(Intervention, iid)
        it.status = "running"
        s.commit()
        t0 = time.perf_counter()
        try:
            content = work_fn(s, org)
        except Exception as e:
            s.rollback()
            it = s.get(Intervention, iid)
            it.status, it.finished_at = "failed", datetime.now(UTC)
            it.error = f"{e.code}: {e.message}" if isinstance(e, AppError) else f"internal_error: {type(e).__name__}"
            s.commit()
            raise
        it = s.get(Intervention, iid)
        _store(s, it, content, kind, it.params, round(time.perf_counter() - t0, 2))
        audit.record(s, action="intervention.estimated" if kind == "c3_estimate" else "intervention.benchmarked",
                     organization_id=org.id, actor_user_id=user_id, target_type="intervention", target_id=iid,
                     details={"label": it.label, "target_sku": it.target_sku, "source": it.source,
                              "content_hash": it.content_hash}, trace_id=trace)
        s.flush()
        return {"intervention_id": str(iid), "label": it.label}

    tasks.add_task(jobs.run_job, factory, job.id, work)
    return job


@router.get("/interventions/candidates")
def candidates(db: DbSession, ctx: Reader, threshold: Annotated[float, Query(gt=0, lt=0.9)] = 0.05):
    """Products with price-cut days in the committed sales data (the possible promotions to study)."""
    org = db.get(Organization, ctx.org_id)
    return {"threshold": threshold, "items": pnl.candidates(load_state(db, org), threshold),
            "adjustments": pnl.ADJUSTMENTS, "default_adjustment": pnl.DEFAULT_ADJUSTMENT}


@router.post("/interventions/estimate", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
def estimate(body: EstimateIn, db: DbSession, ctx: Creator, tasks: BackgroundTasks, factory: Factory):
    roles = [s for s in (body.target_sku, body.substitute_sku, body.complement_sku) if s]
    if len(set(roles)) != len(roles):
        raise AppError(422, "duplicate_sku", "Target, substitute and complement must be different products")
    i = Intervention(organization_id=ctx.org_id, source="org_data", target_sku=body.target_sku,
                     substitute_sku=body.substitute_sku, complement_sku=body.complement_sku,
                     params=body.model_dump(), created_by=ctx.user.id,
                     data_fingerprint=current_fingerprint(db, ctx.org_id))

    def work_fn(s: Session, org: Organization) -> dict:
        state = load_state(s, org)
        known = {p.sku for p in state.products} | {ln.sku for ln in state.so_lines}
        missing = [x for x in roles if x not in known]
        if missing:
            raise AppError(404, "unknown_sku", f"No product or sales found for {', '.join(missing)}")
        it = s.get(Intervention, i.id)
        it.is_synthetic = state.is_synthetic
        return engine.analyse_org(state, target=body.target_sku, substitute=body.substitute_sku,
                                  complement=body.complement_sku, threshold=body.price_cut_threshold,
                                  adjustment=list(body.adjustment), assumptions_confirmed=body.assumptions_confirmed,
                                  days=body.promotion_days, seed=body.seed)

    return _launch(db, ctx, tasks, factory, i, "c3_estimate", work_fn)


@router.post("/interventions/benchmark", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
def run_benchmark(body: BenchmarkIn, db: DbSession, ctx: Creator, tasks: BackgroundTasks, factory: Factory):
    i = Intervention(organization_id=ctx.org_id, source="synthetic_benchmark", params=body.model_dump(),
                     created_by=ctx.user.id, is_synthetic=True)
    return _launch(db, ctx, tasks, factory, i, "c3_benchmark",
                   lambda s, org: engine.benchmark(**body.model_dump()))


@router.get("/interventions", response_model=Page[InterventionOut])
def list_interventions(db: DbSession, ctx: Reader, limit: Annotated[int, Query(ge=1, le=100)] = 20,
                       offset: Annotated[int, Query(ge=0)] = 0):
    base = select(Intervention).where(Intervention.organization_id == ctx.org_id)
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    items = db.scalars(base.order_by(Intervention.created_at.desc()).limit(limit).offset(offset)).all()
    fp = current_fingerprint(db, ctx.org_id)
    return Page[InterventionOut](items=[_out(i, fp) for i in items], total=total, limit=limit, offset=offset)


@router.get("/interventions/{intervention_id}", response_model=InterventionDetailOut)
def get_intervention(intervention_id: uuid.UUID, db: DbSession, ctx: Reader):
    i = db.scalar(select(Intervention).options(selectinload(Intervention.estimates))
                  .where(Intervention.id == intervention_id))
    if i is None or i.organization_id != ctx.org_id:
        raise not_found("Intervention")
    job = db.scalar(select(Job.id).where(Job.organization_id == ctx.org_id,
                                         Job.params["intervention_id"].as_string() == str(i.id)))
    return _out(i, current_fingerprint(db, ctx.org_id), detail=True, job_id=job)

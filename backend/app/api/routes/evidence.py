"""C2 decision evidence readiness and value of information."""

import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import DbSession, OrgContext, require
from app.core.errors import AppError, not_found
from app.core.rbac import Permission
from app.models import DecisionRequest, EvidenceSnapshot, EvidenceSubmission, Organization
from app.schemas.evidence import (
    DecisionRequestDetailOut,
    DecisionRequestIn,
    DecisionRequestOut,
    EvaluationParams,
    SubmissionIn,
    VoiIn,
)
from app.schemas.identity import Page
from app.services import audit
from app.services.c1.state import current_fingerprint
from app.services.c2 import engine
from app.services.c2.context import build_context
from app.services.c2.requirements import DECISION_TYPES, REQUIREMENTS, SUBMITTABLE

router = APIRouter(tags=["evidence"])
Reader = Annotated[OrgContext, Depends(require(Permission.DECISION_READ))]
Creator = Annotated[OrgContext, Depends(require(Permission.DECISION_CREATE))]


def _check_type(decision_type: str) -> None:
    if decision_type not in DECISION_TYPES:
        raise AppError(422, "unsupported_decision_type", f"Unsupported decision type '{decision_type}'",
                       {"supported": sorted(DECISION_TYPES)})


def _org(db: Session, ctx: OrgContext) -> Organization:
    return db.get(Organization, ctx.org_id)


def _evaluate(db: Session, ctx: OrgContext, decision_type: str, sku: str, as_of: date | None,
              params: EvaluationParams, submissions: list | None = None) -> dict:
    c = build_context(db, _org(db, ctx), decision_type, sku, as_of, submissions)
    return engine.evaluate(c, threshold=params.voi_threshold, deadline_days=params.deadline_days,
                           horizon=params.horizon_days, samples=params.samples, seed=params.seed)


def _snapshot(db: Session, ctx: OrgContext, req: DecisionRequest) -> EvidenceSnapshot:
    params = EvaluationParams(**req.parameters)
    content = _evaluate(db, ctx, req.decision_type, req.scope["sku"], req.as_of, params, list(req.submissions))
    seq = (db.scalar(select(func.max(EvidenceSnapshot.seq)).where(EvidenceSnapshot.request_id == req.id)) or 0) + 1
    snap = EvidenceSnapshot(
        organization_id=ctx.org_id, request_id=req.id, seq=seq, readiness_status=content["readiness_status"],
        recommended_action=content["recommended_action"], data_fingerprint=content["data_fingerprint"],
        reconciliation_run_id=uuid.UUID(content["reconciliation_run_id"]) if content["reconciliation_run_id"]
        else None, model_version=content["engine_version"], content=content,
        content_hash=engine.content_hash(content), created_by=ctx.user.id)
    db.add(snap)
    db.flush()
    audit.record(db, action="evidence.evaluated", organization_id=ctx.org_id, actor_user_id=ctx.user.id,
                 target_type="decision_request", target_id=req.id,
                 details={"seq": seq, "readiness": snap.readiness_status, "action": snap.recommended_action,
                          "content_hash": snap.content_hash}, trace_id=ctx.trace_id)
    return snap


def _out(db: Session, req: DecisionRequest, fingerprint: str, detail: bool = False):
    snaps = list(req.snapshots)
    last = snaps[-1] if snaps else None
    base = dict(id=req.id, decision_type=req.decision_type, scope=req.scope, question=req.question, as_of=req.as_of,
                parameters=req.parameters, created_at=req.created_at, evaluations=len(snaps),
                readiness_status=last.readiness_status if last else None,
                recommended_action=last.recommended_action if last else None,
                is_synthetic=last.content.get("is_synthetic") if last else None,
                stale=bool(last and last.data_fingerprint != fingerprint))
    if detail:
        return DecisionRequestDetailOut(**base, snapshots=snaps, submissions=list(req.submissions))
    return DecisionRequestOut(**base)


def _get(db: Session, ctx: OrgContext, request_id: uuid.UUID) -> DecisionRequest:
    req = db.get(DecisionRequest, request_id, options=[selectinload(DecisionRequest.snapshots),
                                                       selectinload(DecisionRequest.submissions)])
    if req is None or req.organization_id != ctx.org_id:
        raise not_found("Decision request")
    return req


@router.get("/decision-readiness/types")
def decision_types(ctx: Reader):
    return [{"key": k, **v, "requirements": [
        {"key": r.key, "label": r.label, "hard": r.hard, "dimension": r.dimension, "acquirable": r.acquirable,
         "cost": r.cost, "days": r.days, "action": r.action} for r in REQUIREMENTS[k]],
        "submittable": {sk: sv for sk, sv in SUBMITTABLE.items()
                        if any(r.key == sv["item"] for r in REQUIREMENTS[k])}}
        for k, v in DECISION_TYPES.items()]


@router.get("/decision-readiness/{decision_type}")
def readiness(decision_type: str, db: DbSession, ctx: Reader, sku: Annotated[str, Query(min_length=1)],
              as_of: date | None = None):
    """Evaluate evidence readiness now, without saving a decision request."""
    _check_type(decision_type)
    return _evaluate(db, ctx, decision_type, sku, as_of, EvaluationParams())


@router.post("/information/voi")
def information_voi(body: VoiIn, db: DbSession, ctx: Reader):
    """Value of information for the uncertain inputs of a decision (not saved)."""
    _check_type(body.decision_type)
    if not DECISION_TYPES[body.decision_type]["voi"]:
        raise AppError(422, "voi_not_modelled", f"No value-of-information model for '{body.decision_type}' yet")
    content = _evaluate(db, ctx, body.decision_type, body.sku, body.as_of, body.parameters)
    return {"decision_type": body.decision_type, "sku": body.sku, "as_of": content["as_of"],
            "readiness_status": content["readiness_status"], "model": content["model"],
            "label": content["label"], "estimate_kind": content["estimate_kind"]}


@router.post("/decision-requests", response_model=DecisionRequestDetailOut, status_code=status.HTTP_201_CREATED)
def create_request(body: DecisionRequestIn, db: DbSession, ctx: Creator):
    _check_type(body.decision_type)
    org = _org(db, ctx)
    c = build_context(db, org, body.decision_type, body.sku, body.as_of)
    req = DecisionRequest(organization_id=ctx.org_id, decision_type=body.decision_type, scope={"sku": body.sku},
                          question=body.question, as_of=c.as_of, parameters=body.parameters.model_dump(),
                          created_by=ctx.user.id)
    db.add(req)
    db.flush()
    audit.record(db, action="decision_request.created", organization_id=ctx.org_id, actor_user_id=ctx.user.id,
                 target_type="decision_request", target_id=req.id,
                 details={"decision_type": req.decision_type, "sku": body.sku, "as_of": req.as_of.isoformat()},
                 trace_id=ctx.trace_id)
    _snapshot(db, ctx, req)
    db.commit()
    return _out(db, _get(db, ctx, req.id), current_fingerprint(db, ctx.org_id), detail=True)


@router.get("/decision-requests", response_model=Page[DecisionRequestOut])
def list_requests(db: DbSession, ctx: Reader, limit: Annotated[int, Query(ge=1, le=200)] = 50,
                  offset: Annotated[int, Query(ge=0)] = 0):
    q = select(DecisionRequest).where(DecisionRequest.organization_id == ctx.org_id)
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    rows = db.scalars(q.options(selectinload(DecisionRequest.snapshots))
                      .order_by(DecisionRequest.created_at.desc()).limit(limit).offset(offset)).all()
    fp = current_fingerprint(db, ctx.org_id)
    return Page(items=[_out(db, r, fp) for r in rows], total=total, limit=limit, offset=offset)


@router.get("/decision-requests/{request_id}", response_model=DecisionRequestDetailOut)
def get_request(request_id: uuid.UUID, db: DbSession, ctx: Reader):
    return _out(db, _get(db, ctx, request_id), current_fingerprint(db, ctx.org_id), detail=True)


@router.post("/decision-requests/{request_id}/evaluate", response_model=DecisionRequestDetailOut)
def reevaluate(request_id: uuid.UUID, db: DbSession, ctx: Creator):
    """Evaluate again, for example after new data was committed or reconciled."""
    req = _get(db, ctx, request_id)
    _snapshot(db, ctx, req)
    db.commit()
    db.expire_all()
    return _out(db, _get(db, ctx, request_id), current_fingerprint(db, ctx.org_id), detail=True)


@router.post("/decision-requests/{request_id}/submissions", response_model=DecisionRequestDetailOut,
             status_code=status.HTTP_201_CREATED)
def submit(request_id: uuid.UUID, body: SubmissionIn, db: DbSession, ctx: Creator):
    """Supply a missing or uncertain item for this request, then re-evaluate. Source data is not changed."""
    req = _get(db, ctx, request_id)
    spec = SUBMITTABLE.get(body.item_key)
    if spec is None or not any(r.key == spec["item"] for r in REQUIREMENTS[req.decision_type]):
        raise AppError(422, "not_submittable", f"'{body.item_key}' cannot be supplied for this decision type",
                       {"allowed": sorted(k for k, v in SUBMITTABLE.items()
                                          if any(r.key == v["item"] for r in REQUIREMENTS[req.decision_type]))})
    if not spec["min"] <= body.value <= spec["max"]:
        raise AppError(422, "out_of_range", f"{spec['label']} must be between {spec['min']:g} and {spec['max']:g}")
    db.add(EvidenceSubmission(organization_id=ctx.org_id, request_id=req.id, item_key=body.item_key,
                              value=Decimal(str(body.value)), note=body.note, submitted_by=ctx.user.id))
    audit.record(db, action="evidence.submitted", organization_id=ctx.org_id, actor_user_id=ctx.user.id,
                 target_type="decision_request", target_id=req.id,
                 details={"item_key": body.item_key, "value": body.value, "note": body.note}, trace_id=ctx.trace_id)
    db.flush()
    db.expire(req, ["submissions"])
    _snapshot(db, ctx, req)
    db.commit()
    db.expire_all()
    return _out(db, _get(db, ctx, request_id), current_fingerprint(db, ctx.org_id), detail=True)

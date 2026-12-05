"""Reports Centre: decision and business reports exported as CSV, JSON or printable HTML."""

import uuid
from collections import Counter
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import select

from app.api.deps import DbSession, OrgContext, require
from app.api.routes import decisions as dec_routes
from app.api.routes import reconciliation as rec_routes
from app.core.errors import AppError, forbidden
from app.core.rbac import Permission, has_permission
from app.models import AuditLog, Decision, Organization, Product, ReconciliationException
from app.services import datamix
from app.services import audit
from app.services.c1 import run as c1run
from app.services.c1.state import current_fingerprint, load_state
from app.services.decisions import execution as exe
from app.services.decisions import record as dar
from app.services.reports import catalogue as cat

router = APIRouter(tags=["reports"])
Exporter = Annotated[OrgContext, Depends(require(Permission.REPORT_EXPORT))]

MEDIA = {"csv": "text/csv; charset=utf-8", "json": "application/json", "html": "text/html; charset=utf-8"}


@router.get("/reports")
def list_reports(ctx: Exporter):
    return [{"key": r.key, "title": r.title, "description": r.description, "formats": list(r.formats),
             "needs_decision": r.needs_decision,
             "allowed": r.extra_permission is None or has_permission(ctx.role, r.extra_permission)}
            for r in cat.REPORTS]


def _decision_view(db, ctx: OrgContext, decision_id: uuid.UUID | None) -> dict:
    if decision_id is None:
        raise AppError(422, "decision_required", "This report needs decision_id")
    d = dec_routes._get(db, ctx, decision_id)
    detail = dec_routes._detail(db, ctx, d).model_dump(mode="json")
    return {**detail, "verification": dar.verify(db, d)}


def _rows(db, ctx: OrgContext, key: str, decision_id: uuid.UUID | None):
    """(columns, rows, body for JSON, synthetic flag) of a tabular report."""
    if key == "decision_register":
        ds = db.scalars(select(Decision).where(Decision.organization_id == ctx.org_id)
                        .order_by(Decision.number, Decision.revision)).all()
        rows = []
        for d in ds:
            m = d.record["plan"]["metrics"]
            last = d.approvals[-1] if d.approvals else None
            rows.append({"ref": dec_routes.ref(d), "title": d.title, "status": d.status,
                         "alternative": d.alternative_key, "modified": d.record["plan"]["modified"],
                         "feasible": d.record["plan"]["feasible"], "purchase_spend": round(m["purchase_spend"], 2),
                         "fill_rate": round(m["fill_rate"], 4), "lowest_cash": round(m["lowest_cash"], 2),
                         "order_lines": m["order_lines"], "created_at": d.created_at.isoformat(),
                         "decided_at": d.decided_at.isoformat() if d.decided_at else None,
                         "last_action": last.action if last else None, "execution_events": len(d.execution_events),
                         "is_synthetic": d.is_synthetic, "record_hash": d.record_hash})
        cols = list(rows[0]) if rows else ["ref", "title", "status"]
        return cols, rows, rows, any(d.is_synthetic for d in ds) if ds else None
    if key == "decision_actions":
        view = _decision_view(db, ctx, decision_id)
        d = dec_routes._get(db, ctx, decision_id)
        events = list(d.execution_events)
        rows = []
        for a in view["record"]["plan"]["actions"]:
            mine = [x for x in events if x.action_seq == a["seq"]]
            rows.append({"seq": a["seq"], "date": a.get("date"), "action": a["action"], "sku": a.get("sku"),
                         "supplier": a.get("supplier"), "qty": a.get("qty"),
                         "amount": round(a["amount"], 2) if a.get("amount") is not None else None,
                         "arrival_date": a.get("arrival_date"), "payment_date": a.get("payment_date"),
                         "executed": ", ".join(f"{x.event_type} {x.event_date.isoformat()}" for x in mine) or None,
                         "deviation": "; ".join(cat._dev(x.deviation) for x in mine) or None,
                         "rationale": a.get("rationale")})
        return list(rows[0]) if rows else ["seq"], rows, {"ref": view["ref"], "actions": rows}, d.is_synthetic
    if key == "inventory_position":
        org = db.get(Organization, ctx.org_id)
        s = load_state(db, org)
        latest = {}
        for snap in s.inventory:
            k = (snap.sku, snap.warehouse)
            if k not in latest or snap.as_of > latest[k].as_of:
                latest[k] = snap
        prods = {p.sku: p for p in db.scalars(select(Product).where(Product.organization_id == ctx.org_id)).all()}
        rows = []
        for (sku, wh), snap in sorted(latest.items()):
            p = prods.get(sku)
            qty = float(snap.on_hand_qty)
            rows.append({"sku": sku, "name": p.name if p else None, "warehouse": wh, "as_of": snap.as_of.isoformat(),
                         "on_hand": qty, "unit_cost": float(p.unit_cost) if p else None,
                         "value_at_cost": round(qty * float(p.unit_cost), 2) if p else None})
        return ["sku", "name", "warehouse", "as_of", "on_hand", "unit_cost", "value_at_cost"], rows, rows, \
            s.is_synthetic if rows else None
    if key == "reconciliation_exceptions":
        r = c1run.latest_run(db, ctx.org_id)
        if r is None:
            raise AppError(404, "no_reconciliation_run", "No reconciliation run yet")
        ex = db.scalars(select(ReconciliationException).where(ReconciliationException.run_id == r.id)
                        .order_by(ReconciliationException.check, ReconciliationException.object_key)).all()
        rows = [{"check": x.check, "code": x.code, "severity": x.severity, "object_type": x.object_type,
                 "object_key": x.object_key, "message": x.message,
                 "amount": str(x.amount) if x.amount is not None else None,
                 "quantity": str(x.quantity) if x.quantity is not None else None} for x in ex]
        cols = ["check", "code", "severity", "object_type", "object_key", "message", "amount", "quantity"]
        return cols, rows, {"run_id": str(r.id), "exceptions": rows}, r.is_synthetic
    if key == "trial_balance":
        tb = rec_routes.trial_balance(db, ctx, None, None)
        return ["account", "name", "type", "debit", "credit", "balance"], tb["accounts"], tb, tb["is_synthetic"]
    if key == "audit_trail":
        logs = db.scalars(select(AuditLog).where(AuditLog.organization_id == ctx.org_id)
                          .order_by(AuditLog.created_at.desc()).limit(1000)).all()
        rows = [{"created_at": x.created_at.isoformat(), "action": x.action,
                 "actor_user_id": str(x.actor_user_id) if x.actor_user_id else None, "target_type": x.target_type,
                 "target_id": x.target_id, "details": x.details, "trace_id": x.trace_id} for x in logs]
        return ["created_at", "action", "actor_user_id", "target_type", "target_id", "details", "trace_id"], rows, \
            rows, None
    raise AppError(404, "unknown_report", f"Unknown report '{key}'")


def executive_body(db, ctx: OrgContext) -> dict:
    kpis = rec_routes.overview_kpis(db, ctx) if has_permission(ctx.role, Permission.FINANCE_READ) else None
    ds = db.scalars(select(Decision).where(Decision.organization_id == ctx.org_id)
                    .order_by(Decision.created_at.desc())).all()
    fp = current_fingerprint(db, ctx.org_id)
    return {"kpis": kpis, "decisions": {
        "total": len(ds), "by_status": dict(Counter(d.status for d in ds)),
        "recent": [{"ref": dec_routes.ref(d), "title": d.title, "status": d.status,
                    "purchase_spend": d.record["plan"]["metrics"]["purchase_spend"],
                    "stale": d.data_fingerprint != fp} for d in ds[:10]]}}


@router.get("/reports/{key}")
def export(key: str, db: DbSession, ctx: Exporter, format_: Annotated[Literal["csv", "json", "html"],
                                                                          Query(alias="format")] = "json",
           decision_id: uuid.UUID | None = None):
    spec = cat.BY_KEY.get(key)
    if spec is None:
        raise AppError(404, "unknown_report", f"Unknown report '{key}'")
    if format_ not in spec.formats:
        raise AppError(422, "unsupported_format", f"'{key}' is available as {', '.join(spec.formats)}")
    if spec.extra_permission and not has_permission(ctx.role, spec.extra_permission):
        raise forbidden(f"This report also needs the {spec.extra_permission.value} permission")
    org = db.get(Organization, ctx.org_id)
    fp = current_fingerprint(db, ctx.org_id)
    if key == "decision_record":
        view = _decision_view(db, ctx, decision_id)
        # header fingerprint = data at generation time, as in every report; the record keeps its own
        m = cat.meta(spec, org.name, fp, view["is_synthetic"],
                     datamix.report_label(db, ctx.org_id, view["is_synthetic"]))
        content = cat.decision_html(view, m) if format_ == "html" else cat.to_json(m, view)
        name = f"{view['ref'].replace(' ', '-')}"
    elif key == "executive_summary":
        body = executive_body(db, ctx)
        k = body["kpis"]
        syn = k.get("is_synthetic") if k and k.get("available") else None
        m = cat.meta(spec, org.name, fp, syn, datamix.report_label(db, ctx.org_id, syn))
        content = cat.executive_html(body, m) if format_ == "html" else cat.to_json(m, body)
        name = "executive-summary"
    else:
        cols, rows, body, synthetic = _rows(db, ctx, key, decision_id)
        m = cat.meta(spec, org.name, fp, synthetic, datamix.report_label(db, ctx.org_id, synthetic))
        content = cat.to_csv(cols, rows, m) if format_ == "csv" else cat.to_json(m, body)
        name = key.replace("_", "-")
    audit.record(db, action="report.exported", organization_id=ctx.org_id, actor_user_id=ctx.user.id,
                 target_type="report", target_id=key,
                 details={"format": format_, "decision_id": str(decision_id) if decision_id else None},
                 trace_id=ctx.trace_id)
    db.commit()
    disp = "inline" if format_ == "html" else "attachment"
    return Response(content=content, media_type=MEDIA[format_],
                    headers={"Content-Disposition": f'{disp}; filename="{name}.{format_}"'})

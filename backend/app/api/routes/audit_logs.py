from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select

from app.api.deps import DbSession, OrgContext, require
from app.core.rbac import Permission
from app.models import AuditLog
from app.schemas.identity import AuditLogOut, Page

router = APIRouter(prefix="/audit-logs", tags=["audit"])


@router.get("", response_model=Page[AuditLogOut])
def list_audit_logs(
    db: DbSession,
    ctx: Annotated[OrgContext, Depends(require(Permission.AUDIT_READ))],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    action: str | None = None,
):
    base = select(AuditLog).where(AuditLog.organization_id == ctx.org_id)
    if action:
        base = base.where(AuditLog.action == action)
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    items = db.scalars(base.order_by(AuditLog.created_at.desc(), AuditLog.id).limit(limit).offset(offset)).all()
    return Page[AuditLogOut](items=[AuditLogOut.model_validate(i) for i in items], total=total, limit=limit, offset=offset)

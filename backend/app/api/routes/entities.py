"""Read-only browsing of committed P2P/O2C records (with lineage back to the source dataset row)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select

from app.api.deps import DbSession, OrgContext, require
from app.core.errors import not_found
from app.core.rbac import Permission
from app.schemas.identity import Page
from app.services.ingestion.entities import ENTITY_MODELS

router = APIRouter(prefix="/entities", tags=["entities"])
Reader = Annotated[OrgContext, Depends(require(Permission.DATA_READ))]

_HIDDEN = {"organization_id"}


def _jsonable(v: Any) -> Any:
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if v is not None and not isinstance(v, (str, int, float, bool)):
        return str(v)
    return v


@router.get("")
def entity_counts(db: DbSession, ctx: Reader) -> dict[str, int]:
    return {name: db.scalar(select(func.count()).select_from(m).where(m.organization_id == ctx.org_id))
            for name, m in ENTITY_MODELS.items()}


@router.get("/{entity}", response_model=Page[dict[str, Any]])
def list_entity(entity: str, db: DbSession, ctx: Reader, limit: Annotated[int, Query(ge=1, le=500)] = 50,
                offset: Annotated[int, Query(ge=0)] = 0):
    model = ENTITY_MODELS.get(entity)
    if model is None:
        raise not_found("Entity type")
    cols = [c for c in model.__table__.columns if c.name not in _HIDDEN]
    base = select(model).where(model.organization_id == ctx.org_id)
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    order = [model.__table__.c[c] for c in ("created_at", "id")]
    rows = db.scalars(base.order_by(*order).limit(limit).offset(offset)).all()
    items = [{c.name: _jsonable(getattr(r, c.key)) for c in cols} for r in rows]
    return Page[dict[str, Any]](items=items, total=total, limit=limit, offset=offset)

from datetime import UTC, datetime

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.deps import DbSession
from app.core.config import get_settings

router = APIRouter(tags=["health"])


@router.get("/health")
def health(db: DbSession):
    s = get_settings()
    try:
        db.execute(text("SELECT 1"))
        db_ok, db_error = True, None
    except Exception as exc:  # report, do not crash the health endpoint
        db_ok, db_error = False, type(exc).__name__
    body = {
        "status": "ok" if db_ok else "degraded",
        "version": s.app_version,
        "environment": s.environment,
        "database": {"ok": db_ok, "dialect": db.get_bind().dialect.name, "error": db_error},
        "time": datetime.now(UTC).isoformat(),
    }
    return JSONResponse(status_code=200 if db_ok else 503, content=body)

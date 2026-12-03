import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.api.deps import DbSession, OrgContext, require
from app.core.errors import not_found
from app.core.rbac import Permission
from app.models import Job
from app.schemas.data import JobOut

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("/{job_id}", response_model=JobOut)
def get_job(job_id: uuid.UUID, db: DbSession, ctx: Annotated[OrgContext, Depends(require(Permission.DATA_READ))]):
    job = db.scalar(select(Job).where(Job.id == job_id, Job.organization_id == ctx.org_id))
    if job is None:
        raise not_found("Job")
    return job

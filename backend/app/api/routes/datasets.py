import csv
import io
import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Query, UploadFile, status
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import DbSession, OrgContext, require
from app.core.config import get_settings
from app.core.errors import AppError, not_found
from app.core.rbac import Permission
from app.db.session import get_session_factory
from app.models import Dataset, DatasetVersion, DataLineage, DataQualityIssue, Job, Organization, RawRow
from app.schemas.data import (
    DatasetDetailOut,
    DatasetOut,
    DatasetVersionOut,
    FieldSpecOut,
    IssueOut,
    JobOut,
    MappingIn,
    RawRowOut,
    TemplateOut,
    VersionDetailOut,
)
from app.schemas.identity import Page
from app.services.ingestion import service
from app.services.ingestion.mapping import check_mapping, suggest_mapping
from app.services.ingestion.templates import TEMPLATES, get_template

router = APIRouter(prefix="/datasets", tags=["datasets"])

Reader = Annotated[OrgContext, Depends(require(Permission.DATA_READ))]
Uploader = Annotated[OrgContext, Depends(require(Permission.DATA_UPLOAD))]
Factory = Annotated[sessionmaker, Depends(get_session_factory)]


def _template_out(t) -> TemplateOut:
    return TemplateOut(
        kind=t.kind, label=t.label, process=t.process, description=t.description, key=list(t.key),
        references=[{"field": r.field, "entity": r.entity} for r in t.references],
        fields=[FieldSpecOut(name=f.name, type=f.type, required=f.required, description=f.description, min=f.min,
                             max=f.max, choices=list(f.choices)) for f in t.fields])


@router.get("/templates", response_model=list[TemplateOut])
def list_templates(_: Reader):
    return [_template_out(t) for t in TEMPLATES.values()]


@router.get("/templates/{kind}.csv", response_class=Response)
def template_csv(kind: str, _: Reader):
    t = get_template(kind)
    if t is None:
        raise not_found("Template")
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerow([f.name for f in t.fields])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="nexusiq_{kind}_template.csv"'})


def _version(db: Session, ctx: OrgContext, version_id: uuid.UUID) -> DatasetVersion:
    v = db.scalar(select(DatasetVersion).where(DatasetVersion.id == version_id,
                                               DatasetVersion.organization_id == ctx.org_id))
    if v is None:
        raise not_found("Dataset version")
    return v


def _dataset_out(db: Session, ds: Dataset) -> DatasetOut:
    out = DatasetOut.model_validate(ds)
    out.version_count = len(ds.versions)
    out.latest_version = DatasetVersionOut.model_validate(ds.versions[-1]) if ds.versions else None
    return out


def _detail(db: Session, v: DatasetVersion) -> VersionDetailOut:
    t = get_template(v.dataset.kind)
    lineage = db.scalars(select(DataLineage).where(DataLineage.version_id == v.id)
                         .order_by(DataLineage.seq)).all()
    preview = db.scalars(select(RawRow).where(RawRow.version_id == v.id).order_by(RawRow.row_number).limit(20)).all()
    return VersionDetailOut(
        version=DatasetVersionOut.model_validate(v),
        dataset=_dataset_out(db, v.dataset),
        suggested_mapping=suggest_mapping(t, v.source_columns),
        mapping_problems=check_mapping(t, v.source_columns, v.mapping),
        profile=v.profile,
        lineage=[{"step": l.step, "details": l.details, "at": l.created_at.isoformat()} for l in lineage],
        preview=[RawRowOut.model_validate(r).model_dump() for r in preview],
    )


@router.post("/upload", response_model=VersionDetailOut, status_code=status.HTTP_201_CREATED)
async def upload_dataset(
    db: DbSession,
    ctx: Uploader,
    file: Annotated[UploadFile, File(description=".csv or .xlsx")],
    kind: Annotated[str, Form(description="Template kind, see GET /datasets/templates")],
    dataset_id: Annotated[uuid.UUID | None, Form()] = None,
    dataset_name: Annotated[str | None, Form(max_length=200)] = None,
    description: Annotated[str | None, Form(max_length=2000)] = None,
):
    limit = get_settings().max_upload_mb * 1024 * 1024
    content = await file.read(limit + 1)
    v = service.upload(db, ctx.organization, ctx.user.id, kind=kind, filename=file.filename or "upload",
                       content=content, dataset_id=dataset_id, dataset_name=dataset_name, description=description,
                       max_bytes=limit, trace_id=ctx.trace_id)
    db.commit()
    return _detail(db, v)


@router.get("", response_model=Page[DatasetOut])
def list_datasets(db: DbSession, ctx: Reader, limit: Annotated[int, Query(ge=1, le=200)] = 50,
                  offset: Annotated[int, Query(ge=0)] = 0, kind: str | None = None):
    base = select(Dataset).where(Dataset.organization_id == ctx.org_id)
    if kind:
        base = base.where(Dataset.kind == kind)
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    items = db.scalars(base.order_by(Dataset.created_at, Dataset.name).limit(limit).offset(offset)).all()
    return Page[DatasetOut](items=[_dataset_out(db, d) for d in items], total=total, limit=limit, offset=offset)


@router.get("/{dataset_id}", response_model=DatasetDetailOut)
def get_dataset(dataset_id: uuid.UUID, db: DbSession, ctx: Reader):
    ds = db.scalar(select(Dataset).where(Dataset.id == dataset_id, Dataset.organization_id == ctx.org_id))
    if ds is None:
        raise not_found("Dataset")
    base = _dataset_out(db, ds)
    return DatasetDetailOut(**base.model_dump(), versions=[DatasetVersionOut.model_validate(v) for v in ds.versions])


@router.get("/versions/{version_id}", response_model=VersionDetailOut)
def get_version(version_id: uuid.UUID, db: DbSession, ctx: Reader):
    return _detail(db, _version(db, ctx, version_id))


@router.put("/versions/{version_id}/mapping", response_model=VersionDetailOut)
def put_mapping(version_id: uuid.UUID, body: MappingIn, db: DbSession, ctx: Uploader):
    v = _version(db, ctx, version_id)
    service.set_mapping(db, ctx.organization, v, body.mapping, ctx.user.id, ctx.trace_id)
    db.commit()
    return _detail(db, v)


@router.get("/versions/{version_id}/rows", response_model=Page[RawRowOut])
def list_rows(version_id: uuid.UUID, db: DbSession, ctx: Reader,
              row_status: Annotated[str | None, Query(alias="status", pattern="^(accepted|rejected|pending)$")] = None,
              limit: Annotated[int, Query(ge=1, le=500)] = 50, offset: Annotated[int, Query(ge=0)] = 0):
    _version(db, ctx, version_id)
    base = select(RawRow).where(RawRow.version_id == version_id)
    if row_status:
        base = base.where(RawRow.status == row_status)
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    items = db.scalars(base.order_by(RawRow.row_number).limit(limit).offset(offset)).all()
    return Page[RawRowOut](items=[RawRowOut.model_validate(r) for r in items], total=total, limit=limit, offset=offset)


@router.get("/versions/{version_id}/issues", response_model=Page[IssueOut])
def list_issues(version_id: uuid.UUID, db: DbSession, ctx: Reader,
                severity: Annotated[str | None, Query(pattern="^(error|warning)$")] = None, code: str | None = None,
                limit: Annotated[int, Query(ge=1, le=500)] = 100, offset: Annotated[int, Query(ge=0)] = 0):
    _version(db, ctx, version_id)
    base = select(DataQualityIssue).where(DataQualityIssue.version_id == version_id)
    if severity:
        base = base.where(DataQualityIssue.severity == severity)
    if code:
        base = base.where(DataQualityIssue.code == code)
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    items = db.scalars(base.order_by(DataQualityIssue.row_number.nulls_first(), DataQualityIssue.id)
                       .limit(limit).offset(offset)).all()
    return Page[IssueOut](items=[IssueOut.model_validate(i) for i in items], total=total, limit=limit, offset=offset)


@router.post("/versions/{version_id}/commit", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
def commit(version_id: uuid.UUID, db: DbSession, ctx: Uploader, tasks: BackgroundTasks, factory: Factory):
    v = _version(db, ctx, version_id)
    if v.status not in service.COMMITTABLE:
        raise AppError(409, "conflict", f"Version is '{v.status}'; only validated versions can be committed")
    v.status = "committing"
    job = service.create_job(db, ctx.org_id, ctx.user.id, "dataset_commit", {"version_id": str(v.id)})
    db.commit()
    user_id, trace = ctx.user.id, ctx.trace_id

    def work(s: Session, j: Job, org: Organization):
        ver = s.get(DatasetVersion, v.id)
        ver.status = "validated"  # service.commit_version expects a validated version
        try:
            return service.commit_version(s, org, ver, user_id, trace)
        except AppError:
            s.rollback()
            ver = s.get(DatasetVersion, v.id)
            ver.status = "validated"
            s.commit()
            raise

    tasks.add_task(service.run_job, factory, job.id, work)
    return job

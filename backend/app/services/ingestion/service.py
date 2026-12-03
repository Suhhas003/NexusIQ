"""Ingestion workflow: upload -> (map) -> validate -> commit.

The ingestion service owns parsing, mapping, validation, profiling and entity creation. It never makes decisions
or posts journal entries ([BRF] §10).
"""

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, conflict, not_found
from app.models import (
    Dataset,
    DatasetVersion,
    DataLineage,
    DataQualityIssue,
    Job,
    Organization,
    RawRow,
)
from app.services import audit
from app.services.ingestion import entities
from app.services.ingestion.mapping import check_mapping, suggest_mapping
from app.services.ingestion.parsing import ParseError, parse_file
from app.services.ingestion.templates import Template, get_template
from app.services.ingestion.validation import validate_rows

log = logging.getLogger("nexusiq.ingestion")

COMMITTABLE = {"validated"}


def _template(kind: str) -> Template:
    t = get_template(kind)
    if t is None:
        raise AppError(422, "unknown_template", f"Unknown dataset template '{kind}'")
    return t


def _lineage(db: Session, v: DatasetVersion, step: str, actor: uuid.UUID | None, **details: Any) -> None:
    db.flush()
    seq = (db.scalar(select(func.max(DataLineage.seq)).where(DataLineage.version_id == v.id)) or 0) + 1
    db.add(DataLineage(version_id=v.id, organization_id=v.organization_id, seq=seq, step=step, details=details,
                       actor_user_id=actor))


def resolve_dataset(db: Session, org: Organization, user_id: uuid.UUID | None, *, kind: str,
                    dataset_id: uuid.UUID | None, name: str | None, description: str | None,
                    is_synthetic: bool) -> Dataset:
    if dataset_id:
        ds = db.scalar(select(Dataset).where(Dataset.id == dataset_id, Dataset.organization_id == org.id))
        if ds is None:
            raise not_found("Dataset")
        if ds.kind != kind:
            raise AppError(422, "kind_mismatch", f"Dataset '{ds.name}' uses template '{ds.kind}', not '{kind}'")
        return ds
    name = (name or _template(kind).label).strip()
    ds = db.scalar(select(Dataset).where(Dataset.organization_id == org.id, Dataset.name == name))
    if ds:
        if ds.kind != kind:
            raise conflict(f"A dataset named '{name}' already exists with template '{ds.kind}'")
        return ds
    ds = Dataset(organization_id=org.id, name=name, kind=kind, description=description, is_synthetic=is_synthetic,
                 created_by=user_id)
    db.add(ds)
    db.flush()
    return ds


def upload(db: Session, org: Organization, user_id: uuid.UUID | None, *, kind: str, filename: str, content: bytes,
           dataset_id: uuid.UUID | None = None, dataset_name: str | None = None, description: str | None = None,
           is_synthetic: bool = False, max_bytes: int | None = None, trace_id: str | None = None) -> DatasetVersion:
    template = _template(kind)
    if max_bytes is not None and len(content) > max_bytes:
        raise AppError(413, "file_too_large", f"File exceeds the {max_bytes // (1024 * 1024)} MB upload limit")
    try:
        parsed = parse_file(filename, content)
    except ParseError as e:
        raise AppError(422, "parse_error", str(e)) from None

    ds = resolve_dataset(db, org, user_id, kind=kind, dataset_id=dataset_id, name=dataset_name,
                         description=description, is_synthetic=is_synthetic)
    dup = db.scalar(select(DatasetVersion).where(DatasetVersion.dataset_id == ds.id,
                                                 DatasetVersion.file_sha256 == parsed.sha256,
                                                 DatasetVersion.status != "failed"))
    if dup is not None:
        raise AppError(409, "duplicate_upload",
                       f"This exact file is already version {dup.version_no} of '{ds.name}'",
                       {"dataset_id": str(ds.id), "version_id": str(dup.id)})

    next_no = (db.scalar(select(func.max(DatasetVersion.version_no)).where(DatasetVersion.dataset_id == ds.id)) or 0) + 1
    v = DatasetVersion(dataset_id=ds.id, organization_id=org.id, version_no=next_no, status="uploaded",
                       source_filename=filename[:255], file_sha256=parsed.sha256, file_size_bytes=parsed.size,
                       source_columns=parsed.columns, row_count=len(parsed.rows), uploaded_by=user_id)
    db.add(v)
    db.flush()
    db.add_all(RawRow(version_id=v.id, organization_id=org.id, row_number=i, data=r)
               for i, r in enumerate(parsed.rows, start=1))
    _lineage(db, v, "parsed", user_id, file_type=parsed.file_type, encoding=parsed.encoding, sheet=parsed.sheet,
             rows=len(parsed.rows), columns=parsed.columns, sha256=parsed.sha256)

    mapping = suggest_mapping(template, parsed.columns)
    v.mapping = mapping
    _lineage(db, v, "mapping_suggested", user_id, mapping=mapping)
    if not check_mapping(template, parsed.columns, mapping):
        validate_version(db, org, v, user_id)
    audit.record(db, action="dataset.upload", organization_id=org.id, actor_user_id=user_id,
                 target_type="dataset_version", target_id=v.id,
                 details={"dataset": ds.name, "kind": kind, "version": next_no, "rows": len(parsed.rows),
                          "file": filename, "synthetic": is_synthetic}, trace_id=trace_id)
    db.flush()
    return v


def set_mapping(db: Session, org: Organization, v: DatasetVersion, mapping: dict[str, str],
                user_id: uuid.UUID | None, trace_id: str | None = None) -> DatasetVersion:
    if v.status not in ("uploaded", "validated"):
        raise conflict(f"Mapping cannot change once a version is {v.status}")
    template = _template(v.dataset.kind)
    mapping = {k: s for k, s in mapping.items() if s}
    problems = check_mapping(template, v.source_columns, mapping)
    if problems:
        raise AppError(422, "invalid_mapping", "The column mapping is not usable", problems)
    v.mapping = mapping
    _lineage(db, v, "mapping_set", user_id, mapping=mapping)
    validate_version(db, org, v, user_id)
    audit.record(db, action="dataset.mapping_change", organization_id=org.id, actor_user_id=user_id,
                 target_type="dataset_version", target_id=v.id, details={"mapping": mapping}, trace_id=trace_id)
    return v


def validate_version(db: Session, org: Organization, v: DatasetVersion, user_id: uuid.UUID | None) -> None:
    template = _template(v.dataset.kind)
    db.flush()  # raw rows added during upload must be visible (sessions run with autoflush=False)
    rows = db.scalars(select(RawRow).where(RawRow.version_id == v.id).order_by(RawRow.row_number)).all()
    ref_kinds = {r.entity for r in template.references}
    if template.kind == "invoices":
        ref_kinds |= {"suppliers", "customers", "purchase_orders", "sales_orders"}
    known = entities.known_keys(db, org.id, ref_kinds)
    ref_types = {"invoice_type": entities.invoice_types(db, org.id)} if template.kind == "payments" else {}
    result = validate_rows(template, [r.data for r in rows], v.mapping, org_currency=org.base_currency,
                           org_timezone=org.timezone, known_keys=known, reference_types=ref_types)

    db.execute(delete(DataQualityIssue).where(DataQualityIssue.version_id == v.id))
    for raw, rr in zip(rows, result.rows, strict=True):
        raw.normalized = rr.normalized
        raw.status = "accepted" if rr.accepted else "rejected"
        raw.errors = [i.as_dict() for i in rr.issues]
        for i in rr.issues:
            db.add(DataQualityIssue(version_id=v.id, organization_id=org.id, row_number=rr.row_number, field=i.field,
                                    code=i.code, severity=i.severity, message=i.message))
    for i in result.file_issues:
        db.add(DataQualityIssue(version_id=v.id, organization_id=org.id, row_number=None, field=i.field, code=i.code,
                                severity=i.severity, message=i.message))
    v.accepted_rows, v.rejected_rows, v.warning_count = result.accepted, result.rejected, result.warnings
    v.profile = result.profile
    v.status = "validated"
    v.validated_at = datetime.now(UTC)
    _lineage(db, v, "validated", user_id, accepted=result.accepted, rejected=result.rejected,
             warnings=result.warnings, issue_counts=result.profile["issue_counts"],
             rules="docs/DATA_TEMPLATES.md")


def commit_version(db: Session, org: Organization, v: DatasetVersion, user_id: uuid.UUID | None,
                   trace_id: str | None = None) -> dict[str, Any]:
    """Re-validate against the current committed state, then upsert accepted rows into entity tables."""
    if v.status not in COMMITTABLE:
        raise conflict(f"Version is '{v.status}'; only validated versions can be committed")
    validate_version(db, org, v, user_id)  # references may have changed since the first validation
    if v.accepted_rows == 0:
        raise AppError(422, "nothing_to_commit", "No accepted rows to commit; fix the rejected rows and re-upload")
    template = _template(v.dataset.kind)
    accepted = db.execute(select(RawRow.row_number, RawRow.normalized)
                          .where(RawRow.version_id == v.id, RawRow.status == "accepted")
                          .order_by(RawRow.row_number)).all()
    stats = entities.commit_rows(db, template, org.id, v.id, [(n, d) for n, d in accepted],
                                 is_synthetic=v.dataset.is_synthetic)
    v.status = "committed"
    v.committed_at = datetime.now(UTC)
    _lineage(db, v, "committed", user_id, entities=stats, rejected_rows_not_committed=v.rejected_rows)
    audit.record(db, action="dataset.commit", organization_id=org.id, actor_user_id=user_id,
                 target_type="dataset_version", target_id=v.id,
                 details={"dataset": v.dataset.name, "version": v.version_no, "entities": stats}, trace_id=trace_id)
    return {"version_id": str(v.id), "entities": stats, "accepted_rows": v.accepted_rows,
            "rejected_rows": v.rejected_rows, "warnings": v.warning_count}


# ---------------- background jobs ----------------

def create_job(db: Session, org_id: uuid.UUID, user_id: uuid.UUID | None, kind: str, params: dict[str, Any]) -> Job:
    job = Job(organization_id=org_id, kind=kind, status="queued", params=params, created_by=user_id)
    db.add(job)
    db.flush()
    return job


def run_job(session_factory: Callable[[], Session], job_id: uuid.UUID,
            work: Callable[[Session, Job, Organization], dict[str, Any]]) -> None:
    """Execute `work` in its own session; record status, result or failure on the Job row."""
    db = session_factory()
    try:
        job = db.get(Job, job_id)
        job.status, job.started_at, job.progress = "running", datetime.now(UTC), 5
        db.commit()
        org = db.get(Organization, job.organization_id)
        try:
            result = work(db, job, org)
            job.result, job.status, job.progress = result, "succeeded", 100
        except AppError as e:
            db.rollback()
            job = db.get(Job, job_id)
            job.status, job.error = "failed", f"{e.code}: {e.message}"
            job.result = {"details": e.details} if e.details else None
        except Exception as e:  # unexpected: record and log, never leave the job "running"
            log.exception("job %s failed", job_id)
            db.rollback()
            job = db.get(Job, job_id)
            job.status, job.error = "failed", f"internal_error: {type(e).__name__}"
        job.finished_at = datetime.now(UTC)
        db.commit()
    finally:
        db.close()

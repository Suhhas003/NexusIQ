"""C1 reconciliation runs, ledger and reconciled KPIs."""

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
from app.models import Job, JournalEntry, LedgerPosting, Organization, ReconciliationException, ReconciliationRun
from app.schemas.data import JobOut
from app.schemas.finance import EntryOut, ExceptionOut, RunDetailOut, RunOut
from app.schemas.identity import Page
from app.services.c1 import run as c1run
from app.services.c1.ledger import ACCOUNTS, DEBIT_NORMAL
from app.services.c1.state import current_fingerprint
from app.services.ingestion import service as jobs

router = APIRouter(tags=["reconciliation"])
FinReader = Annotated[OrgContext, Depends(require(Permission.FINANCE_READ))]
Reconciler = Annotated[OrgContext, Depends(require(Permission.FINANCE_RECONCILE))]
Factory = Annotated[sessionmaker, Depends(get_session_factory)]


def _run_out(r: ReconciliationRun, fingerprint: str, detail: bool = False) -> RunOut:
    base = dict(id=r.id, status=r.status, created_at=r.created_at, finished_at=r.finished_at,
                data_fingerprint=r.data_fingerprint, is_synthetic=r.is_synthetic, period_start=r.period_start,
                period_end=r.period_end, error=r.error, stale=r.data_fingerprint != fingerprint,
                source_version_count=len(r.source_versions or []), exceptions=(r.summary or {}).get("exceptions", {}))
    if detail:
        return RunDetailOut(**base, summary=r.summary, assumptions=r.assumptions)
    return RunOut(**base)


def _get_run(db: Session, ctx: OrgContext, run_id: uuid.UUID | None) -> ReconciliationRun:
    if run_id is None:
        r = c1run.latest_run(db, ctx.org_id)
        if r is None:
            raise AppError(404, "no_reconciliation", "No successful reconciliation run yet. Run reconciliation first.")
        return r
    r = db.get(ReconciliationRun, run_id)
    if r is None or r.organization_id != ctx.org_id:
        raise not_found("Reconciliation run")
    return r


@router.post("/reconciliation/runs", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
def start_run(db: DbSession, ctx: Reconciler, tasks: BackgroundTasks, factory: Factory):
    running = db.scalar(select(func.count()).select_from(ReconciliationRun).where(
        ReconciliationRun.organization_id == ctx.org_id, ReconciliationRun.status == "running"))
    if running:
        raise AppError(409, "run_in_progress", "A reconciliation run is already in progress")
    run = ReconciliationRun(organization_id=ctx.org_id, created_by=ctx.user.id,
                            data_fingerprint=current_fingerprint(db, ctx.org_id))
    db.add(run)
    db.flush()
    job = jobs.create_job(db, ctx.org_id, ctx.user.id, "reconciliation_run", {"run_id": str(run.id)})
    db.commit()
    user_id, trace, run_id = ctx.user.id, ctx.trace_id, run.id

    def work(s: Session, j: Job, org: Organization):
        try:
            return c1run.execute(s, org, user_id, run_id, trace)
        except Exception as e:
            s.rollback()
            r = s.get(ReconciliationRun, run_id)
            r.status, r.finished_at = "failed", datetime.now(UTC)
            r.error = f"{e.code}: {e.message}" if isinstance(e, AppError) else f"internal_error: {type(e).__name__}"
            s.commit()
            raise

    tasks.add_task(jobs.run_job, factory, job.id, work)
    return job


@router.get("/reconciliation/runs", response_model=Page[RunOut])
def list_runs(db: DbSession, ctx: FinReader, limit: Annotated[int, Query(ge=1, le=100)] = 20,
              offset: Annotated[int, Query(ge=0)] = 0):
    base = select(ReconciliationRun).where(ReconciliationRun.organization_id == ctx.org_id)
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    runs = db.scalars(base.order_by(ReconciliationRun.created_at.desc()).limit(limit).offset(offset)).all()
    fp = current_fingerprint(db, ctx.org_id)
    return Page[RunOut](items=[_run_out(r, fp) for r in runs], total=total, limit=limit, offset=offset)


@router.get("/reconciliation/runs/latest", response_model=RunDetailOut)
def latest(db: DbSession, ctx: FinReader):
    return _run_out(_get_run(db, ctx, None), current_fingerprint(db, ctx.org_id), detail=True)


@router.get("/reconciliation/runs/{run_id}", response_model=RunDetailOut)
def get_run(run_id: uuid.UUID, db: DbSession, ctx: FinReader):
    return _run_out(_get_run(db, ctx, run_id), current_fingerprint(db, ctx.org_id), detail=True)


@router.get("/reconciliation/runs/{run_id}/exceptions", response_model=Page[ExceptionOut])
def list_exceptions(run_id: uuid.UUID, db: DbSession, ctx: FinReader, check: str | None = None,
                    severity: str | None = None, code: str | None = None,
                    limit: Annotated[int, Query(ge=1, le=500)] = 50, offset: Annotated[int, Query(ge=0)] = 0):
    r = _get_run(db, ctx, run_id)
    base = select(ReconciliationException).where(ReconciliationException.run_id == r.id)
    for col, val in ((ReconciliationException.check, check), (ReconciliationException.severity, severity),
                     (ReconciliationException.code, code)):
        if val:
            base = base.where(col == val)
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    order = select(ReconciliationException).where(ReconciliationException.id.in_(select(base.subquery().c.id)))
    sev_rank = {"error": 0, "warning": 1, "info": 2}
    rows = sorted(db.scalars(order).all(), key=lambda x: (sev_rank.get(x.severity, 3), x.check, x.code, x.object_key))
    return Page[ExceptionOut](items=[ExceptionOut.model_validate(x) for x in rows[offset:offset + limit]],
                              total=total, limit=limit, offset=offset)


# ---------------- ledger ----------------

@router.get("/ledger/accounts")
def accounts(_: FinReader):
    return [{"account": k, "name": v[0], "type": v[1], "normal_balance": "debit" if v[1] in DEBIT_NORMAL else "credit"}
            for k, v in ACCOUNTS.items()]


@router.get("/ledger/trial-balance")
def trial_balance(db: DbSession, ctx: FinReader, run_id: uuid.UUID | None = None,
                  as_of: Annotated[date | None, Query(description="Balances at the close of this date")] = None):
    r = _get_run(db, ctx, run_id)
    q = (select(LedgerPosting.account, func.sum(LedgerPosting.debit), func.sum(LedgerPosting.credit))
         .join(JournalEntry, JournalEntry.id == LedgerPosting.entry_id).where(LedgerPosting.run_id == r.id))
    if as_of is not None:
        q = q.where(JournalEntry.entry_date <= as_of)
    sums = {a: (dr, cr) for a, dr, cr in db.execute(q.group_by(LedgerPosting.account)).all()}
    if r.summary.get("journal_entries") and db.scalar(
            select(func.count()).select_from(LedgerPosting).where(LedgerPosting.run_id == r.id)) == 0:
        raise AppError(410, "postings_pruned", "Postings are kept for the latest run only; re-run reconciliation")
    rows, td, tc = [], 0, 0
    for code, (name, typ) in ACCOUNTS.items():
        if code not in sums:
            continue
        dr, cr = sums[code]
        td, tc = td + dr, tc + cr
        rows.append({"account": code, "name": name, "type": typ, "debit": str(dr), "credit": str(cr),
                     "balance": str(dr - cr if typ in DEBIT_NORMAL else cr - dr)})
    return {"run_id": str(r.id), "as_of": as_of.isoformat() if as_of else None, "accounts": rows,
            "total_debit": str(td), "total_credit": str(tc), "balanced": td == tc, "is_synthetic": r.is_synthetic}


@router.get("/ledger/entries", response_model=Page[EntryOut])
def entries(db: DbSession, ctx: FinReader, run_id: uuid.UUID | None = None, account: str | None = None,
            source_type: str | None = None, source_key: str | None = None, date_from: date | None = None,
            date_to: date | None = None, limit: Annotated[int, Query(ge=1, le=200)] = 50,
            offset: Annotated[int, Query(ge=0)] = 0):
    r = _get_run(db, ctx, run_id)
    base = select(JournalEntry).where(JournalEntry.run_id == r.id)
    if account:
        base = base.where(JournalEntry.id.in_(select(LedgerPosting.entry_id).where(
            LedgerPosting.run_id == r.id, LedgerPosting.account == account)))
    if source_type:
        base = base.where(JournalEntry.source_type == source_type)
    if source_key:
        base = base.where(JournalEntry.source_key.startswith(source_key))
    if date_from:
        base = base.where(JournalEntry.entry_date >= date_from)
    if date_to:
        base = base.where(JournalEntry.entry_date <= date_to)
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    rows = db.scalars(base.options(selectinload(JournalEntry.postings)).order_by(JournalEntry.entry_no)
                      .limit(limit).offset(offset)).all()
    return Page[EntryOut](items=[EntryOut.model_validate(e) for e in rows], total=total, limit=limit, offset=offset)


# ---------------- overview KPIs ----------------

@router.get("/overview/kpis")
def overview_kpis(db: DbSession, ctx: FinReader):
    """Reconciled KPIs from the latest successful run; `available` is false until a run exists."""
    r = c1run.latest_run(db, ctx.org_id)
    if r is None:
        return {"available": False, "reason": "No reconciliation run yet"}
    s = r.summary
    return {"available": True, "run_id": str(r.id), "computed_at": r.finished_at.isoformat() if r.finished_at else None,
            "stale": r.data_fingerprint != current_fingerprint(db, ctx.org_id), "is_synthetic": r.is_synthetic,
            "period_start": r.period_start.isoformat() if r.period_start else None,
            "period_end": r.period_end.isoformat() if r.period_end else None,
            "kpis": s.get("kpis"), "weekly": s.get("weekly"), "checks": s.get("checks"),
            "exceptions": s.get("exceptions"), "aging": s.get("aging"),
            "ledger_balanced": s.get("trial_balance", {}).get("balanced"),
            "purchase_match": _purchase_match(s.get("purchase_orders") or []),
            "trend": _trend(s.get("weekly") or [], r.period_start, r.period_end)}


def _purchase_match(rows: list[dict]) -> dict:
    """Three-way match status of purchase orders: matched, in progress (not fully received or invoiced), mismatched."""
    out = {"total": len(rows), "matched": 0, "in_progress": 0, "mismatched": 0}
    for row in rows:
        k = {"matched": "matched", "over_invoiced": "mismatched"}.get(row["status"], "in_progress")
        out[k] += 1
    out["matched_pct"] = round(100 * out["matched"] / len(rows), 1) if rows else None
    return out


def _trend(weekly: list[dict], start: date | None, end: date | None) -> dict | None:
    """Change between the last two complete weeks of the period (a trailing partial week is ignored)."""
    if not weekly or start is None or end is None:
        return None
    complete = [w for w in weekly if int(w["week"]) * 7 <= (end - start).days]  # weeks are 1-based
    if len(complete) < 2:
        return None
    prev, last = complete[-2], complete[-1]

    def pct(a: str, b: str) -> float | None:
        a_, b_ = float(a), float(b)
        return round((b_ - a_) / abs(a_) * 100, 1) if a_ else None

    gp = lambda w: float(w["revenue"]) - float(w["cogs"])  # noqa: E731
    return {"week": int(last["week"]), "previous_week": int(prev["week"]),
            "revenue_pct": pct(prev["revenue"], last["revenue"]),
            "gross_profit_pct": round((gp(last) - gp(prev)) / abs(gp(prev)) * 100, 1) if gp(prev) else None,
            "closing_cash_pct": pct(prev["closing_cash"], last["closing_cash"])}

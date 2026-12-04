"""Execute a C1 reconciliation run and persist its results."""

import uuid
from collections import Counter
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import JournalEntry, LedgerPosting, Organization, ReconciliationException, ReconciliationRun
from app.services import audit
from app.services.c1 import ledger, process, reconcile
from app.services.c1.state import load_state

ASSUMPTIONS = [
    "Inventory is valued at standard cost (products.unit_cost); PO price differences go to purchase price variance.",
    "Snapshots (inventory, cash) are positions at the start of their as_of date; movements in [opening, closing) "
    "roll the opening snapshot forward to the closing one.",
    "Opening receivables and payables are assumed to be zero; only the opening cash and inventory snapshots are "
    "posted as opening balances.",
    "All amounts are in the organization's base currency (no FX).",
    "Supplier invoices carry no quantities, so three-way match compares invoiced amount with received quantity "
    "valued at PO prices (tolerance: the larger of 1.00 and 0.5 %).",
    "Event timestamps without an offset were interpreted in the organization's timezone at import.",
]


def latest_run(db: Session, org_id: uuid.UUID, *, succeeded_only: bool = True) -> ReconciliationRun | None:
    q = select(ReconciliationRun).where(ReconciliationRun.organization_id == org_id)
    if succeeded_only:
        q = q.where(ReconciliationRun.status == "succeeded")
    return db.scalars(q.order_by(ReconciliationRun.created_at.desc()).limit(1)).first()


def execute(db: Session, org: Organization, user_id: uuid.UUID | None, run_id: uuid.UUID | None = None,
            trace_id: str | None = None) -> dict:
    state = load_state(db, org)
    if state.record_count() == 0:
        raise AppError(422, "no_data", "There are no committed business records to reconcile yet")
    run = db.get(ReconciliationRun, run_id) if run_id else None
    if run is None:
        run = ReconciliationRun(organization_id=org.id, created_by=user_id, data_fingerprint=state.fingerprint)
        db.add(run)
    run.data_fingerprint = state.fingerprint
    run.source_versions = sorted(state.source_versions)
    run.is_synthetic = state.is_synthetic
    db.flush()

    period = ledger.determine_period(state)
    entries, findings = ledger.post(state, period)
    findings += reconcile.check_ledger(entries)
    inv_rows, f = reconcile.inventory_rollforward(state, period)
    findings += f
    cash_rows, cash_series, f = reconcile.cash_rollforward(state, period)
    findings += f
    po_rows, f = reconcile.three_way_match(state, period)
    findings += f
    o2c, f = reconcile.order_to_cash(state, period)
    findings += f
    aging, f = reconcile.payments_check(state, period)
    findings += f
    proc, f = process.mine(state)
    findings += f
    tb = ledger.trial_balance(entries)

    # Only the latest successful run keeps journal postings (they are reproducible from the source versions).
    old = [r.id for r in db.scalars(select(ReconciliationRun).where(
        ReconciliationRun.organization_id == org.id, ReconciliationRun.id != run.id)).all()]
    if old:
        db.execute(delete(LedgerPosting).where(LedgerPosting.run_id.in_(old)))
        db.execute(delete(JournalEntry).where(JournalEntry.run_id.in_(old)))

    for no, e in enumerate(entries, start=1):
        je = JournalEntry(organization_id=org.id, run_id=run.id, entry_no=no, entry_date=e.entry_date,
                          source_type=e.source_type, source_key=e.source_key, rule=e.rule,
                          description=e.description[:300], is_synthetic=e.is_synthetic)
        je.postings = [LedgerPosting(organization_id=org.id, run_id=run.id, line_no=i, account=ln.account,
                                     debit=ln.debit, credit=ln.credit, sku=ln.sku, quantity=ln.quantity,
                                     counterparty=ln.counterparty) for i, ln in enumerate(e.lines, start=1)]
        db.add(je)
    for x in findings:
        db.add(ReconciliationException(organization_id=org.id, run_id=run.id, check=x.check, code=x.code,
                                       severity=x.severity, object_type=x.object_type, object_key=x.object_key[:200],
                                       message=x.message, amount=x.amount, quantity=x.quantity, details=x.details))

    sev = Counter(x.severity for x in findings)
    checks = {}
    for name in ("ledger_balance", "inventory_rollforward", "cash_rollforward", "three_way_match", "order_to_cash",
                 "payments", "process_conformance", "posting"):
        fs = [x for x in findings if x.check == name]
        c = Counter(x.severity for x in fs)
        checks[name] = {"status": "fail" if c["error"] else "warn" if c["warning"] else "pass",
                        "errors": c["error"], "warnings": c["warning"], "info": c["info"],
                        "codes": dict(Counter(x.code for x in fs))}
    run.period_start, run.period_end = period.start, period.end
    run.summary = {
        "record_count": state.record_count(),
        "journal_entries": len(entries),
        "postings": sum(len(e.lines) for e in entries),
        "trial_balance": tb,
        "kpis": reconcile.kpis(entries, period),
        "weekly": reconcile.weekly_series(entries, period),
        "inventory_rollforward": inv_rows,
        "cash_rollforward": cash_rows,
        "cash_daily": cash_series,
        "purchase_orders": po_rows,
        "order_to_cash": o2c[0] if o2c else {},
        "aging": aging,
        "suppliers": process.supplier_performance(state),
        "customers": process.customer_behaviour(state),
        "checks": checks,
        "exceptions": {"error": sev["error"], "warning": sev["warning"], "info": sev["info"]},
        "accounts": {k: {"name": v[0], "type": v[1]} for k, v in ledger.ACCOUNTS.items()},
    }
    run.process = proc
    run.assumptions = ASSUMPTIONS + ([] if period.opening_from_snapshots else [
        "No opening snapshots were found: opening balances are taken as zero and the period starts at the first "
        "transaction."])
    run.status = "succeeded"
    run.finished_at = datetime.now(UTC)
    audit.record(db, action="reconciliation.run", organization_id=org.id, actor_user_id=user_id,
                 target_type="reconciliation_run", target_id=str(run.id),
                 details={"fingerprint": state.fingerprint, "entries": len(entries),
                          "exceptions": run.summary["exceptions"]}, trace_id=trace_id)
    db.commit()
    return {"run_id": str(run.id), "journal_entries": len(entries), "exceptions": run.summary["exceptions"],
            "balanced": tb["balanced"], "is_synthetic": state.is_synthetic}

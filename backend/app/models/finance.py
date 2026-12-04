"""Phase 3 (C1): financially reconciled business state.

A *reconciliation run* rebuilds derived state deterministically from the committed P2P/O2C records:

* a double-entry journal (one balanced entry per business event, posted by fixed rules),
* inventory and cash roll-forwards between snapshots,
* three-way (PO / goods receipt / supplier invoice) and order-to-cash matching,
* process-mining results over the event log.

Runs are immutable records of what the data said at that moment (`data_fingerprint` + `source_versions`), so later
phases can cite exactly which reconciled state a decision used. Journal postings are kept only for the latest
successful run (they are fully reproducible from the source versions); run summaries and exceptions are kept.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Index, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, utcnow
from app.models.business import Money, Qty


def _org_fk() -> Mapped[uuid.UUID]:
    return mapped_column(Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)


class ReconciliationRun(IdMixin, Base):
    __tablename__ = "reconciliation_runs"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    status: Mapped[str] = mapped_column(String(20), default="running", nullable=False)  # running|succeeded|failed
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"),
                                                         nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # sha256 over the sorted ids of every committed dataset version used; changes whenever the inputs change.
    data_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    source_versions: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    period_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    period_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    summary: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    process: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    assumptions: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class JournalEntry(IdMixin, Base):
    __tablename__ = "journal_entries"
    __table_args__ = (Index("ix_journal_entries_run_source", "run_id", "source_type", "source_key"),)

    organization_id: Mapped[uuid.UUID] = _org_fk()
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("reconciliation_runs.id", ondelete="CASCADE"),
                                              index=True, nullable=False)
    entry_no: Mapped[int] = mapped_column(Integer, nullable=False)  # deterministic order within the run
    entry_date: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    source_type: Mapped[str] = mapped_column(String(30), nullable=False)  # goods_receipt | invoice | ...
    source_key: Mapped[str] = mapped_column(String(200), nullable=False)
    rule: Mapped[str] = mapped_column(String(50), nullable=False)
    description: Mapped[str] = mapped_column(String(300), nullable=False)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    postings: Mapped[list["LedgerPosting"]] = relationship(back_populates="entry", cascade="all, delete-orphan",
                                                           order_by="LedgerPosting.line_no")


class LedgerPosting(IdMixin, Base):
    __tablename__ = "ledger_postings"
    __table_args__ = (Index("ix_ledger_postings_run_account", "run_id", "account"),)

    organization_id: Mapped[uuid.UUID] = _org_fk()
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("reconciliation_runs.id", ondelete="CASCADE"),
                                              nullable=False)
    entry_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("journal_entries.id", ondelete="CASCADE"),
                                                index=True, nullable=False)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    account: Mapped[str] = mapped_column(String(10), nullable=False)
    debit: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"), nullable=False)
    credit: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"), nullable=False)
    sku: Mapped[str | None] = mapped_column(String(100), nullable=True)
    quantity: Mapped[Decimal | None] = mapped_column(Qty, nullable=True)
    counterparty: Mapped[str | None] = mapped_column(String(100), nullable=True)
    entry: Mapped[JournalEntry] = relationship(back_populates="postings")


class ReconciliationException(IdMixin, Base):
    """A finding from a reconciliation check. Exceptions are reported, never auto-corrected."""

    __tablename__ = "reconciliation_exceptions"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("reconciliation_runs.id", ondelete="CASCADE"),
                                              index=True, nullable=False)
    check: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    code: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    severity: Mapped[str] = mapped_column(String(10), nullable=False)  # error | warning | info
    object_type: Mapped[str] = mapped_column(String(50), nullable=False)
    object_key: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    amount: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    quantity: Mapped[Decimal | None] = mapped_column(Qty, nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

"""Phase 4 (C2): decision-specific evidence readiness and value of information.

A *decision request* names a supported decision type, its scope (for example one SKU) and the date the decision is
taken (`as_of`). Each evaluation of a request writes an immutable *evidence snapshot*: the checklist of required
evidence with its provenance, the readiness status from hard gates, the value-of-information estimates and the
recommended action (proceed / request information / conservative alternatives / abstain). Snapshots are hashed so the
decision record (Phase 7) can cite exactly what the evidence said.

When a manager supplies a missing item, it is stored as an *evidence submission* scoped to the request. Submissions
never overwrite the committed business records: the source data stays as imported, and the submission is shown with
its own provenance (who entered it, when, and their note).
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, utcnow


def _org_fk() -> Mapped[uuid.UUID]:
    return mapped_column(Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)


def _user_fk() -> Mapped[uuid.UUID | None]:
    return mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class DecisionRequest(IdMixin, Base):
    __tablename__ = "decision_requests"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    decision_type: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    scope: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)  # e.g. {"sku": "SKU-A"}
    question: Mapped[str | None] = mapped_column(Text, nullable=True)
    as_of: Mapped[date] = mapped_column(Date, nullable=False)
    parameters: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_by: Mapped[uuid.UUID | None] = _user_fk()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    snapshots: Mapped[list["EvidenceSnapshot"]] = relationship(
        back_populates="request", cascade="all, delete-orphan", order_by="EvidenceSnapshot.seq")
    submissions: Mapped[list["EvidenceSubmission"]] = relationship(
        back_populates="request", cascade="all, delete-orphan", order_by="EvidenceSubmission.created_at")


class EvidenceSnapshot(IdMixin, Base):
    __tablename__ = "evidence_snapshots"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    request_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("decision_requests.id", ondelete="CASCADE"),
                                                  index=True, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)  # 1, 2, ... evaluations of the same request
    readiness_status: Mapped[str] = mapped_column(String(20), nullable=False)  # READY|CONDITIONAL|INSUFFICIENT
    recommended_action: Mapped[str] = mapped_column(String(30), nullable=False)
    data_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    reconciliation_run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("reconciliation_runs.id", ondelete="SET NULL"), nullable=True)
    model_version: Mapped[str] = mapped_column(String(50), nullable=False)
    content: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)  # sha256 of canonical JSON content
    created_by: Mapped[uuid.UUID | None] = _user_fk()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    request: Mapped[DecisionRequest] = relationship(back_populates="snapshots")


class EvidenceSubmission(IdMixin, Base):
    __tablename__ = "evidence_submissions"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    request_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("decision_requests.id", ondelete="CASCADE"),
                                                  index=True, nullable=False)
    item_key: Mapped[str] = mapped_column(String(50), nullable=False)
    value: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    submitted_by: Mapped[uuid.UUID | None] = _user_fk()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    request: Mapped[DecisionRequest] = relationship(back_populates="submissions")

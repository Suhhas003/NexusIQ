"""Phase 7 (C5): Decision Assurance Records, approvals, execution and outcome evaluation.

A *decision* commits the organization to one plan alternative. Its **assurance record** (DAR) is composed when the
decision is created. It cites every upstream artifact by id and SHA-256 content hash:

* the evidence snapshots;
* the C3 intervention;
* the C4 plan;
* the stress test.

It also copies the parts a reviewer needs: actions, constraint checks, labels, assumptions and caveats. The record
itself is hashed.

*Approvals* and *execution events* are append-only. Each entry stores the hash of the previous entry, forming a hash
chain, so an edited or deleted row is detectable. The decision row anchors each chain's head (hash and length),
so deleting the newest entries is detectable too. The ORM refuses UPDATE and DELETE on them, see `_append_only`.

A modification never edits a decision. It creates a new revision, and the earlier one is marked superseded.

An *outcome evaluation* compares the decision's predicted outcome with a SIMULATED or OBSERVED realisation. It also
compares with a baseline policy replayed on the same draws.
"""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import JSON, Date, DateTime, Float, ForeignKey, Integer, String, Text, Uuid, event
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, utcnow


def _org_fk() -> Mapped[uuid.UUID]:
    return mapped_column(Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)


def _user_fk() -> Mapped[uuid.UUID | None]:
    return mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class Decision(IdMixin, Base):
    __tablename__ = "decisions"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    number: Mapped[int] = mapped_column(Integer, nullable=False)  # DAR-0001, ... per organization
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("decisions.id", ondelete="SET NULL"),
                                                        nullable=True)
    decision_type: Mapped[str] = mapped_column(String(50), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    # pending_approval | approved | rejected | superseded | executing | closed
    status: Mapped[str] = mapped_column(String(20), default="pending_approval", index=True, nullable=False)
    plan_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("plans.id", ondelete="RESTRICT"), nullable=False)
    alternative_key: Mapped[str] = mapped_column(String(40), nullable=False)
    scenario_run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("scenario_runs.id", ondelete="SET NULL"), nullable=True)
    intervention_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("interventions.id", ondelete="SET NULL"), nullable=True)
    data_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_synthetic: Mapped[bool] = mapped_column(default=False, nullable=False)
    record: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    record_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # Chain anchors: the newest entry's hash and the entry count of each trail, updated on every append. Verification
    # requires each chain to end exactly here, so deleting the newest entries is detected (M8 experiment E6).
    approval_head: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approval_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    execution_head: Mapped[str | None] = mapped_column(String(64), nullable=True)
    execution_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_by: Mapped[uuid.UUID | None] = _user_fk()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    approvals: Mapped[list["Approval"]] = relationship(
        back_populates="decision", cascade="all, delete-orphan", order_by="Approval.seq")
    execution_events: Mapped[list["ExecutionEvent"]] = relationship(
        back_populates="decision", cascade="all, delete-orphan", order_by="ExecutionEvent.seq")
    outcomes: Mapped[list["OutcomeEvaluation"]] = relationship(
        back_populates="decision", cascade="all, delete-orphan", order_by="OutcomeEvaluation.created_at")


class Approval(IdMixin, Base):
    """Append-only approval trail: submitted, approved, rejected, modified (a new revision), closed."""

    __tablename__ = "approvals"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    decision_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("decisions.id", ondelete="CASCADE"), index=True,
                                                   nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = _user_fk()
    actor_role: Mapped[str | None] = mapped_column(String(30), nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    gates: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    record_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    prev_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entry_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    decision: Mapped[Decision] = relationship(back_populates="approvals")


class ExecutionEvent(IdMixin, Base):
    """Append-only execution log against the decision's actions, with the deviation from plan."""

    __tablename__ = "execution_events"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    decision_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("decisions.id", ondelete="CASCADE"), index=True,
                                                   nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(30), nullable=False)
    action_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sku: Mapped[str | None] = mapped_column(String(100), nullable=True)
    event_date: Mapped[date] = mapped_column(Date, nullable=False)
    quantity: Mapped[float | None] = mapped_column(Float, nullable=True)
    amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    deviation: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_user_id: Mapped[uuid.UUID | None] = _user_fk()
    prev_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entry_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    decision: Mapped[Decision] = relationship(back_populates="execution_events")


class OutcomeEvaluation(IdMixin, Base):
    __tablename__ = "outcome_evaluations"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    decision_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("decisions.id", ondelete="CASCADE"), index=True,
                                                   nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # SIMULATED | OBSERVED
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="queued", nullable=False)
    verdict: Mapped[str | None] = mapped_column(String(30), nullable=True)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID | None] = _user_fk()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    decision: Mapped[Decision] = relationship(back_populates="outcomes")


class AppendOnlyError(RuntimeError):
    pass


def _append_only(mapper, connection, target):  # noqa: ARG001 - SQLAlchemy event signature
    raise AppendOnlyError(f"{type(target).__name__} rows are append-only")


for _model in (Approval, ExecutionEvent):
    event.listen(_model, "before_update", _append_only)
    event.listen(_model, "before_delete", _append_only)

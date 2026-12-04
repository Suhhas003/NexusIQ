"""Phase 6 (C4): liquidity-constrained replenishment plans and their stress tests.

A *plan* is one optimisation run over a horizon: its stored problem (inputs with provenance), its alternatives
(CP-SAT plans under different settings plus a rule-based baseline), each alternative's ordered actions and
constraint report, and the stress tests (*scenario runs*) played against an alternative. Results are immutable once
written and carry SHA-256 content hashes for the decision record.
"""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, utcnow


class Plan(IdMixin, Base):
    __tablename__ = "plans"

    organization_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("organizations.id", ondelete="CASCADE"),
                                                       index=True, nullable=False)
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="queued", nullable=False)  # job status
    outcome: Mapped[str | None] = mapped_column(String(20), nullable=True)  # FEASIBLE | INFEASIBLE
    recommended: Mapped[str | None] = mapped_column(String(40), nullable=True)
    fallback: Mapped[str | None] = mapped_column(String(40), nullable=True)
    intervention_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("interventions.id", ondelete="SET NULL"), nullable=True)
    data_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_synthetic: Mapped[bool] = mapped_column(default=False, nullable=False)
    problem: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"),
                                                         nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    alternatives: Mapped[list["PlanAlternative"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan", order_by="PlanAlternative.seq")
    scenario_runs: Mapped[list["ScenarioRun"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan", order_by="ScenarioRun.created_at")


class PlanAlternative(IdMixin, Base):
    __tablename__ = "plan_alternatives"

    plan_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("plans.id", ondelete="CASCADE"), index=True,
                                               nullable=False)
    organization_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("organizations.id", ondelete="CASCADE"),
                                                       index=True, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    key: Mapped[str] = mapped_column(String(40), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # optimised | least_violation | baseline
    feasible: Mapped[bool] = mapped_column(Boolean, nullable=False)
    recommended: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    fallback: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    objective: Mapped[float | None] = mapped_column(Float, nullable=True)
    purchase_spend: Mapped[float | None] = mapped_column(Float, nullable=True)
    lowest_cash: Mapped[float | None] = mapped_column(Float, nullable=True)
    fill_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    settings: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    constraint_results: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)

    plan: Mapped[Plan] = relationship(back_populates="alternatives")
    actions: Mapped[list["PlanAction"]] = relationship(cascade="all, delete-orphan", order_by="PlanAction.seq")


class PlanAction(IdMixin, Base):
    __tablename__ = "plan_actions"

    alternative_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("plan_alternatives.id", ondelete="CASCADE"),
                                                      index=True, nullable=False)
    organization_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("organizations.id", ondelete="CASCADE"),
                                                       index=True, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    action_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    sku: Mapped[str | None] = mapped_column(String(100), nullable=True)
    supplier_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    quantity: Mapped[float | None] = mapped_column(Float, nullable=True)
    amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)


class ScenarioRun(IdMixin, Base):
    __tablename__ = "scenario_runs"

    plan_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("plans.id", ondelete="CASCADE"), index=True,
                                               nullable=False)
    organization_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("organizations.id", ondelete="CASCADE"),
                                                       index=True, nullable=False)
    alternative_key: Mapped[str] = mapped_column(String(40), nullable=False)
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="queued", nullable=False)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"),
                                                         nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    plan: Mapped[Plan] = relationship(back_populates="scenario_runs")

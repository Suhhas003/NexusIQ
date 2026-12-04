"""Phase 5 (C3): causal, spillover-aware evaluation of one bounded intervention (a promotional price cut).

An *intervention* is one analysis run: either on the organization's committed sales data (``source = org_data``) or
on the synthetic structural causal model with known ground truth (``source = synthetic_benchmark``). Its per-product,
per-estimator results are stored as *intervention estimates*; the software versions, seeds and timings as a *model
run*. Results are immutable once the run succeeds and carry a SHA-256 ``content_hash`` for the decision record.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, utcnow


class Intervention(IdMixin, Base):
    __tablename__ = "interventions"

    organization_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("organizations.id", ondelete="CASCADE"),
                                                       index=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(50), default="price_promotion", nullable=False)
    source: Mapped[str] = mapped_column(String(30), nullable=False)  # org_data | synthetic_benchmark
    target_sku: Mapped[str | None] = mapped_column(String(100), nullable=True)
    substitute_sku: Mapped[str | None] = mapped_column(String(100), nullable=True)
    complement_sku: Mapped[str | None] = mapped_column(String(100), nullable=True)
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="queued", nullable=False)
    label: Mapped[str | None] = mapped_column(String(40), nullable=True)
    data_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_synthetic: Mapped[bool] = mapped_column(default=False, nullable=False)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"),
                                                         nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    estimates: Mapped[list["InterventionEstimate"]] = relationship(
        back_populates="intervention", cascade="all, delete-orphan", order_by="InterventionEstimate.seq")


class InterventionEstimate(IdMixin, Base):
    __tablename__ = "intervention_estimates"

    intervention_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("interventions.id", ondelete="CASCADE"),
                                                       index=True, nullable=False)
    organization_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("organizations.id", ondelete="CASCADE"),
                                                       index=True, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)  # target | substitute | complement
    sku: Mapped[str | None] = mapped_column(String(100), nullable=True)
    estimator: Mapped[str] = mapped_column(String(20), nullable=False)
    ate: Mapped[float | None] = mapped_column(Float, nullable=True)
    ci_low: Mapped[float | None] = mapped_column(Float, nullable=True)
    ci_high: Mapped[float | None] = mapped_column(Float, nullable=True)
    baseline: Mapped[float | None] = mapped_column(Float, nullable=True)
    true_ate: Mapped[float | None] = mapped_column(Float, nullable=True)  # synthetic benchmark only
    n: Mapped[int] = mapped_column(Integer, nullable=False)
    n_treated: Mapped[int] = mapped_column(Integer, nullable=False)
    refutations: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    intervention: Mapped[Intervention] = relationship(back_populates="estimates")


class ModelRun(IdMixin, Base):
    __tablename__ = "model_runs"

    organization_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("organizations.id", ondelete="CASCADE"),
                                                       index=True, nullable=False)
    intervention_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("interventions.id", ondelete="CASCADE"), index=True, nullable=True)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    model_version: Mapped[str] = mapped_column(String(60), nullable=False)
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    software: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

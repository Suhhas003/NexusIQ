import uuid
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class EvaluationParams(BaseModel):
    voi_threshold: float = Field(500.0, ge=0, description="Net value of information (rupees) that justifies asking")
    deadline_days: int = Field(7, ge=0, le=365, description="Days available to collect information")
    horizon_days: int = Field(42, ge=7, le=120)
    samples: int = Field(2000, ge=200, le=20000)
    seed: int = 2026


class DecisionRequestIn(BaseModel):
    decision_type: str
    sku: str = Field(min_length=1, max_length=100)
    question: str | None = Field(None, max_length=2000)
    as_of: date | None = None
    parameters: EvaluationParams = EvaluationParams()


class SubmissionIn(BaseModel):
    item_key: str
    value: float
    note: str | None = Field(None, max_length=500)


class VoiIn(BaseModel):
    decision_type: str = "inventory_replenishment"
    sku: str = Field(min_length=1, max_length=100)
    as_of: date | None = None
    parameters: EvaluationParams = EvaluationParams()


class SnapshotOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    seq: int
    readiness_status: str
    recommended_action: str
    data_fingerprint: str
    reconciliation_run_id: uuid.UUID | None
    model_version: str
    content_hash: str
    created_at: datetime
    content: dict[str, Any]


class SubmissionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    item_key: str
    value: float
    note: str | None
    created_at: datetime


class DecisionRequestOut(BaseModel):
    """A decision request with its latest evaluation summary."""

    id: uuid.UUID
    decision_type: str
    scope: dict[str, Any]
    question: str | None
    as_of: date
    parameters: dict[str, Any]
    created_at: datetime
    evaluations: int
    readiness_status: str | None
    recommended_action: str | None
    is_synthetic: bool | None
    stale: bool = False


class DecisionRequestDetailOut(DecisionRequestOut):
    snapshots: list[SnapshotOut]
    submissions: list[SubmissionOut]

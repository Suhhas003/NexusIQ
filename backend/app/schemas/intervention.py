from datetime import datetime
from typing import Any, Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field

Adjustment = Literal["weekday", "trend", "traffic_proxy"]


class EstimateIn(BaseModel):
    target_sku: str = Field(min_length=1, max_length=100)
    substitute_sku: str | None = Field(default=None, max_length=100)
    complement_sku: str | None = Field(default=None, max_length=100)
    price_cut_threshold: float = Field(default=0.05, gt=0, lt=0.9)
    adjustment: list[Adjustment] = Field(default_factory=lambda: ["weekday", "trend"])
    assumptions_confirmed: bool = False
    promotion_days: int = Field(default=14, ge=1, le=120)
    seed: int = Field(default=0, ge=0, le=2**31 - 1)


class BenchmarkIn(BaseModel):
    stores: int = Field(default=40, ge=5, le=200)
    weeks: int = Field(default=52, ge=8, le=156)
    seed: int = Field(default=7, ge=0, le=2**31 - 1)
    confounding: float = Field(default=1.0, ge=0, le=3)


class EstimateRowOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    role: str
    sku: str | None
    estimator: str
    ate: float | None
    ci_low: float | None
    ci_high: float | None
    baseline: float | None
    true_ate: float | None
    n: int
    n_treated: int
    refutations: list[dict[str, Any]]
    note: str | None


class InterventionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    kind: str
    source: str
    target_sku: str | None
    substitute_sku: str | None
    complement_sku: str | None
    params: dict[str, Any]
    status: str
    label: str | None
    is_synthetic: bool
    content_hash: str | None
    error: str | None
    created_at: datetime
    finished_at: datetime | None
    stale: bool = False


class InterventionDetailOut(InterventionOut):
    result: dict[str, Any] | None
    estimates: list[EstimateRowOut]
    job_id: uuid.UUID | None = None

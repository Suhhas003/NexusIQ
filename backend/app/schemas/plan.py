from datetime import datetime
from typing import Any, Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field

ScenarioKey = Literal["base", "supplier_delay", "partial_delivery", "order_rejected", "late_collection",
                      "demand_surge", "demand_drop", "combined", "random_mix"]


class OptimizeIn(BaseModel):
    horizon_days: int = Field(default=42, ge=14, le=56)
    skus: list[str] | None = Field(default=None, max_length=200)
    demand_uplift: float = Field(default=0.0, ge=-0.9, le=3.0)
    sku_uplift: dict[str, float] = Field(default_factory=dict)
    min_cash: float | None = Field(default=None, ge=0)
    cash_buffer: float = Field(default=0.0, ge=0, le=2)
    service_level: float = Field(default=0.95, ge=0.5, le=1.0)
    budget: float | None = Field(default=None, gt=0)
    order_cost: float | None = Field(default=None, ge=0)  # None: the default for the organization's currency
    holding_rate: float = Field(default=0.24, ge=0, le=1)
    shortage_penalty: float = Field(default=0.2, ge=0, le=5)
    cover_days: float = Field(default=7.0, ge=0, le=30)
    intervention_id: uuid.UUID | None = None


class SimulateIn(BaseModel):
    alternative: str | None = Field(default=None, max_length=40)  # default: the recommended plan
    scenarios: list[ScenarioKey] = Field(
        default_factory=lambda: ["base", "supplier_delay", "partial_delivery", "late_collection", "demand_surge",
                                 "combined"], min_length=1, max_length=9)
    runs: int = Field(default=5, ge=1, le=20)
    seed: int = Field(default=0, ge=0, le=2**31 - 1)
    replan: bool = True


class ScenarioRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    alternative_key: str
    params: dict[str, Any]
    status: str
    result: dict[str, Any] | None
    content_hash: str | None
    error: str | None
    seconds: float | None
    created_at: datetime
    finished_at: datetime | None


class PlanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    params: dict[str, Any]
    status: str
    outcome: str | None
    recommended: str | None
    fallback: str | None
    intervention_id: uuid.UUID | None
    is_synthetic: bool
    content_hash: str | None
    error: str | None
    created_at: datetime
    finished_at: datetime | None
    stale: bool = False


class PlanDetailOut(PlanOut):
    result: dict[str, Any] | None
    scenario_runs: list[ScenarioRunOut]
    job_id: uuid.UUID | None = None

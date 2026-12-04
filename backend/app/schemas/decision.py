import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ScenarioKey = Literal["base", "supplier_delay", "partial_delivery", "order_rejected", "late_collection",
                      "demand_surge", "demand_drop", "combined", "random_mix"]


class DecisionIn(BaseModel):
    plan_id: uuid.UUID
    alternative: str | None = Field(None, description="Plan alternative; defaults to the planner's recommendation")
    scenario_run_id: uuid.UUID | None = Field(
        None, description="Stress test to cite; defaults to the latest one of the chosen alternative")
    title: str | None = Field(None, max_length=200)
    rationale: str | None = Field(None, max_length=4000)


class OrderIn(BaseModel):
    sku: str = Field(min_length=1, max_length=100)
    day: int = Field(ge=0, le=60)
    qty: int = Field(ge=0, le=10_000_000)


class ModifyIn(BaseModel):
    orders: list[OrderIn] = Field(max_length=500)
    comment: str = Field(min_length=3, max_length=4000)


class ApproveIn(BaseModel):
    comment: str | None = Field(None, max_length=4000)
    acknowledge_warnings: bool = False


class CommentIn(BaseModel):
    comment: str = Field(min_length=3, max_length=4000)


class ExecutionIn(BaseModel):
    event_type: Literal["order_placed", "order_received", "payment_made", "action_skipped", "note"]
    action_seq: int | None = None
    event_date: date
    quantity: float | None = Field(None, ge=0)
    amount: float | None = Field(None, ge=0)
    note: str | None = Field(None, max_length=4000)


class OutcomeIn(BaseModel):
    kind: Literal["SIMULATED", "OBSERVED"] = "SIMULATED"
    scenario: ScenarioKey = "base"
    runs: int = Field(20, ge=2, le=100)
    seed: int = 0


class ApprovalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    seq: int
    action: str
    actor_user_id: uuid.UUID | None
    actor_role: str | None
    actor_name: str | None = None
    comment: str | None
    gates: list[dict[str, Any]]
    record_hash: str
    prev_hash: str | None
    entry_hash: str
    created_at: datetime


class ExecutionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    seq: int
    event_type: str
    action_seq: int | None
    sku: str | None
    event_date: date
    quantity: float | None
    amount: float | None
    deviation: dict[str, Any]
    note: str | None
    actor_user_id: uuid.UUID | None
    prev_hash: str | None
    entry_hash: str
    created_at: datetime


class OutcomeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    kind: str
    params: dict[str, Any]
    status: str
    verdict: str | None
    result: dict[str, Any] | None
    content_hash: str | None
    error: str | None
    created_at: datetime
    finished_at: datetime | None


class DecisionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    number: int
    revision: int
    parent_id: uuid.UUID | None
    ref: str = ""
    decision_type: str
    title: str
    status: str
    plan_id: uuid.UUID
    alternative_key: str
    scenario_run_id: uuid.UUID | None
    intervention_id: uuid.UUID | None
    is_synthetic: bool
    record_hash: str
    created_by: uuid.UUID | None
    created_at: datetime
    decided_at: datetime | None
    closed_at: datetime | None
    stale: bool = False
    purchase_spend: float | None = None
    order_lines: int | None = None
    feasible: bool | None = None


class DecisionDetailOut(DecisionOut):
    rationale: str | None
    record: dict[str, Any]
    approvals: list[ApprovalOut]
    execution_events: list[ExecutionOut]
    outcomes: list[OutcomeOut]
    children: list[uuid.UUID] = []
    gates: list[dict[str, Any]] | None = None
    gate_summary: dict[str, Any] | None = None
    can_approve: bool = False
    executed: dict[str, Any] | None = None

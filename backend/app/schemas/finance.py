import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict


class RunOut(BaseModel):
    """A reconciliation run. `stale` is true when committed data changed after the run."""

    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    status: str
    created_at: datetime
    finished_at: datetime | None
    data_fingerprint: str
    is_synthetic: bool
    period_start: date | None
    period_end: date | None
    error: str | None
    stale: bool = False
    source_version_count: int = 0
    exceptions: dict[str, int] = {}


class RunDetailOut(RunOut):
    summary: dict[str, Any]
    assumptions: list[str]


class ExceptionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    check: str
    code: str
    severity: str
    object_type: str
    object_key: str
    message: str
    amount: Decimal | None
    quantity: Decimal | None
    details: dict[str, Any]


class PostingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    line_no: int
    account: str
    debit: Decimal
    credit: Decimal
    sku: str | None
    quantity: Decimal | None
    counterparty: str | None


class EntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    entry_no: int
    entry_date: date
    source_type: str
    source_key: str
    rule: str
    description: str
    is_synthetic: bool
    postings: list[PostingOut]

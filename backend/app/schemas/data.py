import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class FieldSpecOut(BaseModel):
    name: str
    type: str
    required: bool
    description: str
    min: float | None
    max: float | None
    choices: list[str]


class TemplateOut(BaseModel):
    kind: str
    label: str
    process: str
    description: str
    key: list[str]
    references: list[dict[str, str]]
    fields: list[FieldSpecOut]


class DatasetVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    dataset_id: uuid.UUID
    version_no: int
    status: str
    source_filename: str
    file_sha256: str
    file_size_bytes: int
    source_columns: list[str]
    mapping: dict[str, str]
    row_count: int
    accepted_rows: int
    rejected_rows: int
    warning_count: int
    uploaded_by: uuid.UUID | None
    created_at: datetime
    validated_at: datetime | None
    committed_at: datetime | None
    error: str | None


class DatasetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    kind: str
    description: str | None
    is_synthetic: bool
    created_at: datetime
    latest_version: DatasetVersionOut | None = None
    version_count: int = 0


class DatasetDetailOut(DatasetOut):
    versions: list[DatasetVersionOut]


class VersionDetailOut(BaseModel):
    version: DatasetVersionOut
    dataset: DatasetOut
    suggested_mapping: dict[str, str]
    mapping_problems: list[str]
    profile: dict[str, Any]
    lineage: list[dict[str, Any]]
    preview: list[dict[str, Any]]


class MappingIn(BaseModel):
    mapping: dict[str, str]


class RawRowOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    row_number: int
    status: str
    data: dict[str, Any]
    normalized: dict[str, Any] | None
    errors: list[dict[str, Any]]


class IssueOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    row_number: int | None
    field: str | None
    code: str
    severity: str
    message: str


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    kind: str
    status: str
    progress: int
    params: dict[str, Any]
    result: dict[str, Any] | None
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None

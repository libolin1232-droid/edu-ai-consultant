from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class SystemCheckResponse(BaseModel):
    code: str
    name: str
    status: Literal["ok", "warning", "error"]
    message: str


class SystemStatusResponse(BaseModel):
    overall_status: Literal["ok", "warning", "error"]
    environment: str
    generated_at: datetime
    checks: list[SystemCheckResponse]


class OperationAuditLogResponse(BaseModel):
    audit_id: UUID
    action: str
    entity_type: str
    entity_id: str | None
    actor_id: UUID | None
    actor_name: str | None
    summary: str
    details: dict = Field(default_factory=dict)
    created_at: datetime


class SystemErrorLogResponse(BaseModel):
    error_id: UUID
    request_id: str
    method: str
    path: str
    status_code: int
    actor_id: UUID | None
    actor_name: str | None
    error_type: str
    safe_message: str
    created_at: datetime

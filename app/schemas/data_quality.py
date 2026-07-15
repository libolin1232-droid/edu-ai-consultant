from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class DataQualityIssue(BaseModel):
    issue_type: str
    severity: str
    customer_id: UUID
    customer_name: str
    owner_id: UUID
    title: str
    detail: str
    action: str
    customer_stage: str
    last_followup_at: datetime | None = None


class DataQualitySummary(BaseModel):
    total_issue_count: int = 0
    high_issue_count: int = 0
    affected_customer_count: int = 0
    missing_outcome_count: int = 0
    followup_quality_count: int = 0
    stale_stage_count: int = 0
    profile_quality_count: int = 0


class DataQualityReportResponse(BaseModel):
    generated_at: datetime
    stale_days: int
    summary: DataQualitySummary
    issues: list[DataQualityIssue]

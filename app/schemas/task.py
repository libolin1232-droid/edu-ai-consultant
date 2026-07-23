from datetime import datetime, timezone
from uuid import UUID

from pydantic import BaseModel, field_validator, model_validator

from app.models.customer import CustomerStage
from app.models.manual_task import ManualTaskPriority, ManualTaskStatus
from app.models.task_resolution import TaskResolutionStatus


class TaskItemResponse(BaseModel):
    task_id: str
    task_type: str
    priority: str
    title: str
    reason: str
    suggested_action: str
    due_at: datetime | None = None
    customer_id: UUID | None = None
    parent_name: str
    student_name: str | None = None
    student_grade: str = ""
    intent_subject: str = ""
    phone: str = ""
    current_stage: CustomerStage | None = None
    source_id: UUID | None = None
    source_type: str | None = None
    assigned_to: UUID | None = None
    created_by: UUID | None = None
    is_overdue: bool = False

    @field_validator("due_at")
    @classmethod
    def restore_due_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value


class TaskCenterResponse(BaseModel):
    total: int
    high_count: int
    overdue_count: int
    appointment_recovery_count: int
    close_action_count: int
    items: list[TaskItemResponse]


class TaskResolveRequest(BaseModel):
    status: TaskResolutionStatus
    notes: str | None = None
    resume_at: datetime | None = None

    @model_validator(mode="after")
    def validate_defer_time(self):
        if self.status == TaskResolutionStatus.DEFERRED and not self.resume_at:
            raise ValueError("稍后处理时请填写恢复时间。")
        return self


class TaskResolutionResponse(BaseModel):
    resolution_id: UUID | None = None
    task_id: str
    task_type: str | None = None
    status: TaskResolutionStatus
    notes: str | None = None
    resume_at: datetime | None = None
    resolved_by: UUID | None = None
    resolver_name: str | None = None
    customer_id: UUID | None = None
    parent_name: str | None = None
    student_grade: str | None = None
    intent_subject: str | None = None
    created_at: datetime | None = None


class ManualTaskCreate(BaseModel):
    title: str
    description: str | None = None
    priority: ManualTaskPriority = ManualTaskPriority.MEDIUM
    due_at: datetime
    assigned_to: UUID | None = None
    customer_id: UUID | None = None


class ManualTaskUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    priority: ManualTaskPriority | None = None
    status: ManualTaskStatus | None = None
    due_at: datetime | None = None
    assigned_to: UUID | None = None
    customer_id: UUID | None = None
    notes: str | None = None


class ManualTaskResponse(BaseModel):
    task_id: UUID
    title: str
    description: str | None = None
    priority: ManualTaskPriority
    status: ManualTaskStatus
    due_at: datetime
    assigned_to: UUID
    created_by: UUID
    customer_id: UUID | None = None
    completed_at: datetime | None = None
    completed_by: UUID | None = None
    deferred_until: datetime | None = None
    notes: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}

    @field_validator("due_at", "completed_at", "deferred_until", "created_at", "updated_at")
    @classmethod
    def restore_manual_task_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value


class ManualTaskTrackingItem(BaseModel):
    task_id: UUID
    title: str
    description: str | None = None
    priority: ManualTaskPriority
    status: ManualTaskStatus
    tracking_status: str
    due_at: datetime
    assigned_to: UUID
    assignee_name: str
    created_by: UUID
    creator_name: str
    customer_id: UUID | None = None
    parent_name: str | None = None
    student_name: str | None = None
    student_grade: str | None = None
    intent_subject: str | None = None
    completed_at: datetime | None = None
    deferred_until: datetime | None = None
    notes: str | None = None
    is_overdue: bool = False
    created_at: datetime
    updated_at: datetime

    @field_validator("due_at", "completed_at", "deferred_until", "created_at", "updated_at")
    @classmethod
    def restore_tracking_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value


class ManualTaskTrackingResponse(BaseModel):
    total: int
    pending: int
    overdue: int
    deferred: int
    resolved: int
    cancelled: int
    items: list[ManualTaskTrackingItem]

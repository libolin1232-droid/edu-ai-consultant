from datetime import datetime, timezone
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.appointment import AppointmentStatus, AppointmentType


class AppointmentCreate(BaseModel):
    customer_id: UUID
    appointment_type: AppointmentType
    scheduled_at: datetime
    source_followup_id: UUID | None = None
    result_notes: str | None = None


class AppointmentUpdate(BaseModel):
    scheduled_at: datetime | None = None
    status: AppointmentStatus | None = None
    result_notes: str | None = None
    rescheduled_to: datetime | None = None
    next_followup_at: datetime | None = None

    @model_validator(mode="after")
    def validate_reschedule(self):
        if self.status == AppointmentStatus.RESCHEDULED and not (self.rescheduled_to or self.scheduled_at):
            raise ValueError("改期时请填写新的邀约时间。")
        return self


class AppointmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    appointment_id: UUID
    customer_id: UUID
    consultant_id: UUID
    source_followup_id: UUID | None = None
    appointment_type: AppointmentType
    scheduled_at: datetime
    status: AppointmentStatus
    result_notes: str | None = None
    rescheduled_to: datetime | None = None
    next_followup_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    @field_validator("scheduled_at", "rescheduled_to", "next_followup_at", "created_at", "updated_at")
    @classmethod
    def restore_utc_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value


class AppointmentChangeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    change_id: UUID
    appointment_id: UUID
    customer_id: UUID
    changed_by: UUID
    change_type: str
    from_status: AppointmentStatus
    to_status: AppointmentStatus
    from_scheduled_at: datetime
    to_scheduled_at: datetime
    from_result_notes: str | None = None
    to_result_notes: str | None = None
    changed_at: datetime

    @field_validator("from_scheduled_at", "to_scheduled_at", "changed_at")
    @classmethod
    def restore_utc_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value

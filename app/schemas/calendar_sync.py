from datetime import datetime, timezone
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.calendar_sync import FeishuCalendarSyncStatus


class CalendarSyncConfigResponse(BaseModel):
    mode: str
    credentials_configured: bool
    live_ready: bool
    calendar_bound: bool
    calendar_id: str | None = None
    binding_error: str | None = None
    pending: int
    synced: int
    failed: int


class CalendarSyncRunRequest(BaseModel):
    confirm_live: bool = False
    include_failed: bool = True
    limit: int = Field(default=100, ge=1, le=300)
    appointment_ids: list[UUID] | None = None


class AppointmentCalendarSyncResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    sync_id: UUID
    appointment_id: UUID
    status: FeishuCalendarSyncStatus
    calendar_id: str | None = None
    event_id: str | None = None
    attendee_open_id: str | None = None
    attempt_count: int
    last_attempt_at: datetime | None = None
    synced_at: datetime | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime

    @field_validator(
        "last_attempt_at",
        "synced_at",
        "created_at",
        "updated_at",
    )
    @classmethod
    def restore_utc_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value


class CalendarSyncRunResponse(BaseModel):
    mode: str
    newly_queued: int
    total: int
    pending: int
    synced: int
    failed: int
    items: list[AppointmentCalendarSyncResponse]

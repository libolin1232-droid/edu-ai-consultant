from datetime import datetime, timezone
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.notification import NotificationScene, NotificationStatus


class NotificationPreviewRequest(BaseModel):
    scenes: list[NotificationScene] = Field(default_factory=lambda: list(NotificationScene))


class NotificationDispatchRequest(NotificationPreviewRequest):
    confirm_live: bool = False


class NotificationCandidateResponse(BaseModel):
    scene: NotificationScene
    recipient_user_id: UUID
    recipient_name: str
    recipient_open_id: str | None = None
    title: str
    content: str
    source_type: str | None = None
    source_id: str | None = None
    dedupe_key: str
    can_send: bool
    blocked_reason: str | None = None
    message_type: str = "text"
    action_url: str | None = None


class NotificationConfigResponse(BaseModel):
    mode: str
    credentials_configured: bool
    live_ready: bool
    bot_setup_required: bool = True
    interactive_cards_ready: bool = False


class NotificationDeliveryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    notification_id: UUID
    scene: NotificationScene
    recipient_user_id: UUID
    recipient_open_id: str | None = None
    title: str
    content: str
    status: NotificationStatus
    source_type: str | None = None
    source_id: str | None = None
    sent_at: datetime | None = None
    response_message_id: str | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime

    @field_validator("sent_at", "created_at", "updated_at")
    @classmethod
    def restore_utc_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value


class NotificationDispatchResponse(BaseModel):
    mode: str
    total: int
    sent: int
    previewed: int
    skipped: int
    failed: int
    items: list[NotificationDeliveryResponse]

from datetime import datetime
from enum import Enum
from uuid import UUID, uuid4

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base, TimestampMixin, WorkspaceScopedMixin


class NotificationScene(str, Enum):
    OVERDUE_FOLLOWUP = "overdue_followup"
    APPOINTMENT_REMINDER = "appointment_reminder"
    APPOINTMENT_RECOVERY = "appointment_recovery"
    MANAGER_DAILY_REPORT = "manager_daily_report"


class NotificationStatus(str, Enum):
    PREVIEW = "preview"
    SENT = "sent"
    FAILED = "failed"
    SKIPPED = "skipped"


class NotificationDelivery(Base, TimestampMixin, WorkspaceScopedMixin):
    __tablename__ = "notification_deliveries"

    notification_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    scene: Mapped[NotificationScene] = mapped_column(
        SAEnum(NotificationScene, name="notification_scene"),
        nullable=False,
    )
    recipient_user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.user_id"),
        nullable=False,
    )
    recipient_open_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[NotificationStatus] = mapped_column(
        SAEnum(NotificationStatus, name="notification_status"),
        nullable=False,
        default=NotificationStatus.PREVIEW,
    )
    source_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    source_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    dedupe_key: Mapped[str] = mapped_column(String(240), nullable=False, index=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    response_message_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

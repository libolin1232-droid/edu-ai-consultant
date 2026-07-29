from datetime import datetime
from enum import Enum
from uuid import UUID, uuid4

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base, TimestampMixin, WorkspaceScopedMixin


class FeishuCalendarBindingStatus(str, Enum):
    READY = "ready"
    FAILED = "failed"


class FeishuCalendarSyncStatus(str, Enum):
    PENDING = "pending"
    SYNCED = "synced"
    FAILED = "failed"


class FeishuCalendarBinding(Base, TimestampMixin, WorkspaceScopedMixin):
    __tablename__ = "feishu_calendar_bindings"
    __table_args__ = (
        UniqueConstraint("workspace_id", name="uq_feishu_calendar_binding_workspace"),
    )

    binding_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    calendar_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[FeishuCalendarBindingStatus] = mapped_column(
        SAEnum(FeishuCalendarBindingStatus, name="feishu_calendar_binding_status"),
        nullable=False,
        default=FeishuCalendarBindingStatus.READY,
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)


class FeishuAppointmentSync(Base, TimestampMixin, WorkspaceScopedMixin):
    __tablename__ = "feishu_appointment_syncs"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "appointment_id",
            name="uq_feishu_appointment_sync_workspace_appointment",
        ),
    )

    sync_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    appointment_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("customer_appointments.appointment_id"),
        nullable=False,
        index=True,
    )
    status: Mapped[FeishuCalendarSyncStatus] = mapped_column(
        SAEnum(FeishuCalendarSyncStatus, name="feishu_calendar_sync_status"),
        nullable=False,
        default=FeishuCalendarSyncStatus.PENDING,
        index=True,
    )
    calendar_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    event_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    attendee_open_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

from datetime import datetime
from enum import Enum
from uuid import UUID, uuid4

from sqlalchemy import DateTime, Enum as SAEnum, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base, TimestampMixin, WorkspaceScopedMixin


class FeishuBitableBindingStatus(str, Enum):
    READY = "ready"
    FAILED = "failed"


class FeishuBitableBinding(Base, TimestampMixin, WorkspaceScopedMixin):
    __tablename__ = "feishu_bitable_bindings"
    __table_args__ = (
        UniqueConstraint("workspace_id", name="uq_feishu_bitable_binding_workspace"),
    )

    binding_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    app_token: Mapped[str] = mapped_column(String(100), nullable=False)
    customer_table_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    appointment_table_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    task_table_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    status: Mapped[FeishuBitableBindingStatus] = mapped_column(
        SAEnum(FeishuBitableBindingStatus, name="feishu_bitable_binding_status"),
        nullable=False,
        default=FeishuBitableBindingStatus.READY,
    )
    last_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

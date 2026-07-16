from enum import Enum
from uuid import UUID, uuid4

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum as SAEnum, ForeignKey, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base, TimestampMixin


class ConversionOutcomeStatus(str, Enum):
    WON = "won"
    LOST = "lost"
    PAUSED = "paused"


class CustomerConversionOutcome(Base, TimestampMixin):
    __tablename__ = "customer_conversion_outcomes"
    __table_args__ = (UniqueConstraint("customer_id", name="uq_customer_conversion_outcome_customer"),)

    outcome_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    customer_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("customers.customer_id"), nullable=False)
    status: Mapped[ConversionOutcomeStatus] = mapped_column(
        SAEnum(ConversionOutcomeStatus, name="conversion_outcome_status"),
        nullable=False,
    )
    course_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    deal_amount: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True)
    lesson_hours: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True)
    loss_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    can_reactivate: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    pause_until: Mapped[str | None] = mapped_column(String(30), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    recorded_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.user_id"), nullable=False)


class CustomerConversionOutcomeHistory(Base):
    __tablename__ = "customer_conversion_outcome_history"

    history_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    original_outcome_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    customer_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("customers.customer_id"), nullable=False, index=True)
    status: Mapped[ConversionOutcomeStatus] = mapped_column(
        SAEnum(ConversionOutcomeStatus, name="conversion_outcome_status", create_constraint=False),
        nullable=False,
    )
    course_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    deal_amount: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True)
    lesson_hours: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True)
    loss_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    can_reactivate: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    pause_until: Mapped[str | None] = mapped_column(String(30), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    recorded_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.user_id"), nullable=False)
    outcome_created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    outcome_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    reactivated_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.user_id"), nullable=False)
    reactivated_to_stage: Mapped[str] = mapped_column(String(40), nullable=False)
    reactivation_reason: Mapped[str] = mapped_column(String(300), nullable=False)
    reactivated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )

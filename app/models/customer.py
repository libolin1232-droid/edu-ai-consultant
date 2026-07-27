from datetime import datetime
from enum import Enum
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, Enum as SAEnum, ForeignKey, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base, TimestampMixin, WorkspaceScopedMixin


class LeadSource(str, Enum):
    AD_LEAD = "ad_lead"
    WALK_IN = "walk_in"
    PARENT_REFERRAL = "parent_referral"
    STUDENT_REFERRAL = "student_referral"
    CAMPUS_EVENT = "campus_event"
    PRIVATE_DOMAIN = "private_domain"
    OTHER = "other"


class CustomerStage(str, Enum):
    NEW_LEAD = "new_lead"
    FIRST_CONTACT = "first_contact"
    CONTACTED_WAIT_INVITE = "contacted_wait_invite"
    CONTACTED_WAIT_TRIAL = "contacted_wait_trial"
    INVITED_WAIT_VISIT = "invited_wait_visit"
    VISITED_WAIT_TRIAL = "visited_wait_trial"
    TRIAL_WAIT_PLAN = "trial_wait_plan"
    QUOTED_WAIT_CLOSE = "quoted_wait_close"
    WON = "won"
    PAUSED = "paused"
    LOST = "lost"


class Customer(Base, TimestampMixin, WorkspaceScopedMixin):
    __tablename__ = "customers"

    customer_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    parent_name: Mapped[str] = mapped_column(String(50), nullable=False)
    student_name: Mapped[str | None] = mapped_column(String(50), nullable=True)
    student_grade: Mapped[str] = mapped_column(String(20), nullable=False)
    intent_subject: Mapped[str] = mapped_column(String(50), nullable=False)
    target_course_type: Mapped[str | None] = mapped_column(String(30), nullable=True)
    lead_source: Mapped[LeadSource] = mapped_column(SAEnum(LeadSource, name="lead_source"), nullable=False)
    phone: Mapped[str] = mapped_column(String(30), nullable=False)
    wechat_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    campus_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    distance_km: Mapped[float | None] = mapped_column(Numeric(6, 2), nullable=True)
    current_school: Mapped[str | None] = mapped_column(String(100), nullable=True)
    current_score_level: Mapped[str | None] = mapped_column(String(50), nullable=True)
    current_learning_status: Mapped[str | None] = mapped_column(Text, nullable=True)
    has_previous_tutoring: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_learning_elsewhere: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    current_stage: Mapped[CustomerStage] = mapped_column(
        SAEnum(CustomerStage, name="customer_stage"),
        nullable=False,
        default=CustomerStage.NEW_LEAD,
    )
    owner_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.user_id"),
        nullable=False,
        index=True,
    )
    pool_manager_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.user_id"),
        nullable=True,
        index=True,
    )
    is_deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class CustomerStageLog(Base):
    __tablename__ = "customer_stage_logs"

    log_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    customer_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("customers.customer_id"), nullable=False)
    from_stage: Mapped[CustomerStage | None] = mapped_column(SAEnum(CustomerStage, name="customer_stage"), nullable=True)
    to_stage: Mapped[CustomerStage] = mapped_column(SAEnum(CustomerStage, name="customer_stage"), nullable=False)
    changed_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.user_id"), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CustomerOwnerTransfer(Base):
    __tablename__ = "customer_owner_transfers"

    transfer_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    customer_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("customers.customer_id"), nullable=False, index=True)
    from_owner_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.user_id"),
        nullable=False,
    )
    to_owner_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.user_id"),
        nullable=False,
    )
    changed_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.user_id"), nullable=False)
    reason: Mapped[str] = mapped_column(String(300), nullable=False)
    transferred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )

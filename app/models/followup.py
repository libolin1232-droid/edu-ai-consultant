from datetime import datetime
from enum import Enum
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, Enum as SAEnum, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base, TimestampMixin
from app.models.customer import CustomerStage


class FollowupChannel(str, Enum):
    PHONE = "phone"
    WECHAT = "wechat"
    WALK_IN = "walk_in"
    TRIAL_SESSION = "trial_session"
    OTHER = "other"


class InvalidReason(str, Enum):
    NOT_ANSWERED = "not_answered"
    REJECTED = "rejected"
    HUNG_UP = "hung_up"
    INVALID_NUMBER = "invalid_number"
    CONTACT_LATER = "contact_later"


class PrimaryObjection(str, Enum):
    PRICE_HIGH = "price_high"
    STUDYING_ELSEWHERE = "studying_elsewhere"
    DISTANCE_FAR = "distance_far"
    SCHEDULE_CONFLICT = "schedule_conflict"
    NEED_CONSIDERATION = "need_consideration"
    CHILD_UNWILLING = "child_unwilling"
    EFFECT_UNCERTAIN = "effect_uncertain"
    CONSULTANT_NOT_TRUSTED = "consultant_not_trusted"
    PROGRESS_MISMATCH_NEED_CUSTOM_CLASS = "progress_mismatch_need_custom_class"
    DEMAND_NOT_URGENT = "demand_not_urgent"
    JUST_ASKING = "just_asking"
    INSUFFICIENT_INFORMATION = "insufficient_information"
    OTHER = "other"


class TrustLevel(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class FollowupResultStatus(str, Enum):
    ONGOING = "ongoing"
    WON = "won"
    LOST = "lost"
    PAUSED = "paused"


class CustomerFollowup(Base, TimestampMixin):
    __tablename__ = "customer_followups"

    followup_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    customer_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("customers.customer_id"), nullable=False)
    consultant_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.user_id"), nullable=False)
    followup_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    channel: Mapped[FollowupChannel] = mapped_column(SAEnum(FollowupChannel, name="followup_channel"), nullable=False)
    is_valid_contact: Mapped[bool] = mapped_column(Boolean, nullable=False)
    invalid_reason: Mapped[InvalidReason | None] = mapped_column(SAEnum(InvalidReason, name="invalid_reason"), nullable=True)
    stage_at_followup: Mapped[CustomerStage] = mapped_column(SAEnum(CustomerStage, name="customer_stage"), nullable=False)
    surface_feedback: Mapped[str] = mapped_column(Text, nullable=False)
    primary_objection: Mapped[PrimaryObjection] = mapped_column(SAEnum(PrimaryObjection, name="primary_objection"), nullable=False)
    secondary_objection: Mapped[PrimaryObjection | None] = mapped_column(SAEnum(PrimaryObjection, name="primary_objection"), nullable=True)
    guessed_real_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    willing_to_visit: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    willing_to_trial: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    decision_maker_role: Mapped[str | None] = mapped_column(String(50), nullable=True)
    student_problem_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    progress_match_status: Mapped[str | None] = mapped_column(String(50), nullable=True)
    need_custom_class: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    trust_in_professionalism: Mapped[TrustLevel | None] = mapped_column(SAEnum(TrustLevel, name="trust_level"), nullable=True)
    communication_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    next_action: Mapped[str] = mapped_column(String(100), nullable=False)
    next_followup_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    result_status: Mapped[FollowupResultStatus | None] = mapped_column(
        SAEnum(FollowupResultStatus, name="followup_result_status"),
        nullable=True,
    )
    loss_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    can_reactivate: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    ai_adopted: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    manual_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_input_text: Mapped[str | None] = mapped_column(Text, nullable=True)

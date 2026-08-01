from enum import Enum
from uuid import UUID, uuid4

from sqlalchemy import Enum as SAEnum, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base, TimestampMixin, WorkspaceScopedMixin


class AISuggestionFeedbackDecision(str, Enum):
    ADOPTED = "adopted"
    NOT_APPLICABLE = "not_applicable"


class AISuggestionFeedback(Base, TimestampMixin, WorkspaceScopedMixin):
    __tablename__ = "ai_suggestion_feedback"
    __table_args__ = (
        UniqueConstraint("suggestion_id", name="uq_ai_suggestion_feedback_suggestion"),
    )

    feedback_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid4
    )
    suggestion_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("ai_suggestions.suggestion_id"),
        nullable=False,
        index=True,
    )
    customer_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("customers.customer_id"),
        nullable=False,
        index=True,
    )
    recorded_by: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.user_id"),
        nullable=False,
        index=True,
    )
    decision: Mapped[AISuggestionFeedbackDecision] = mapped_column(
        SAEnum(AISuggestionFeedbackDecision, name="ai_suggestion_feedback_decision"),
        nullable=False,
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(30), nullable=False, default="workbench")

from datetime import datetime
from enum import Enum
from uuid import UUID, uuid4

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base


class AISuggestionType(str, Enum):
    FOLLOWUP_STRATEGY = "followup_strategy"
    KNOWLEDGE_RECOMMENDATION = "knowledge_recommendation"
    CONFIDENCE_FEEDBACK = "confidence_feedback"


class AISuggestionStatus(str, Enum):
    SUCCESS = "success"
    FALLBACK_RULE = "fallback_rule"
    FAILED = "failed"


class AISuggestion(Base):
    __tablename__ = "ai_suggestions"

    suggestion_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    followup_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("customer_followups.followup_id"), nullable=False)
    customer_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("customers.customer_id"), nullable=False)
    suggestion_type: Mapped[AISuggestionType] = mapped_column(
        SAEnum(AISuggestionType, name="ai_suggestion_type"),
        nullable=False,
    )
    model_provider: Mapped[str | None] = mapped_column(String(50), nullable=True)
    model_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    conflict_warning: Mapped[str | None] = mapped_column(Text, nullable=True)
    strategy_direction: Mapped[str | None] = mapped_column(Text, nullable=True)
    recommended_script: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence_feedback: Mapped[str | None] = mapped_column(Text, nullable=True)
    knowledge_tip: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    token_input: Mapped[int | None] = mapped_column(Integer, nullable=True)
    token_output: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[AISuggestionStatus] = mapped_column(
        SAEnum(AISuggestionStatus, name="ai_suggestion_status"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

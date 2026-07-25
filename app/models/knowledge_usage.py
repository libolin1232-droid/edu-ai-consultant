from enum import Enum
from uuid import UUID, uuid4

from sqlalchemy import Enum as SAEnum, ForeignKey
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base, TimestampMixin, WorkspaceScopedMixin


class KnowledgeUsageEventType(str, Enum):
    COPIED = "copied"
    ADOPTED = "adopted"


class KnowledgeUsageEvent(Base, TimestampMixin, WorkspaceScopedMixin):
    __tablename__ = "knowledge_usage_events"

    event_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    knowledge_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("knowledge_items.knowledge_id"),
        nullable=False,
        index=True,
    )
    event_type: Mapped[KnowledgeUsageEventType] = mapped_column(
        SAEnum(KnowledgeUsageEventType, name="knowledge_usage_event_type"),
        nullable=False,
    )
    customer_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("customers.customer_id"),
        nullable=True,
        index=True,
    )
    followup_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("customer_followups.followup_id"),
        nullable=True,
    )
    suggestion_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("ai_suggestions.suggestion_id"),
        nullable=True,
    )
    recorded_by: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.user_id"),
        nullable=False,
        index=True,
    )

from enum import Enum
from uuid import UUID, uuid4

from sqlalchemy import Boolean, Enum as SAEnum, JSON, String, Text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base, TimestampMixin


class KnowledgeItemType(str, Enum):
    SALES = "sales"
    SUBJECT = "subject"
    STUDENT_PSYCHOLOGY = "student_psychology"
    SCHOOL_INFO = "school_info"
    INSPIRATION_CASE = "inspiration_case"


class KnowledgeItem(Base, TimestampMixin):
    __tablename__ = "knowledge_items"

    knowledge_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    item_type: Mapped[KnowledgeItemType] = mapped_column(
        SAEnum(KnowledgeItemType, name="knowledge_item_type"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(80), nullable=False)
    scenario: Mapped[str | None] = mapped_column(String(120), nullable=True)
    stage: Mapped[str | None] = mapped_column(String(120), nullable=True)
    objection: Mapped[str | None] = mapped_column(String(80), nullable=True)
    grade: Mapped[str | None] = mapped_column(String(80), nullable=True)
    subject: Mapped[str | None] = mapped_column(String(80), nullable=True)
    school_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    topic: Mapped[str | None] = mapped_column(String(120), nullable=True)
    parent_expression: Mapped[str | None] = mapped_column(Text, nullable=True)
    real_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    wrong_way: Mapped[str | None] = mapped_column(Text, nullable=True)
    strategy: Mapped[str | None] = mapped_column(Text, nullable=True)
    script: Mapped[str | None] = mapped_column(Text, nullable=True)
    next_action: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence_feedback: Mapped[str | None] = mapped_column(Text, nullable=True)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    talking_points: Mapped[str | None] = mapped_column(Text, nullable=True)
    diagnostic_questions: Mapped[str | None] = mapped_column(Text, nullable=True)
    recommended_action: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_file: Mapped[str | None] = mapped_column(String(200), nullable=True)
    tags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    priority: Mapped[str] = mapped_column(String(20), nullable=False, default="P1")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.ai_suggestion import AISuggestionStatus, AISuggestionType


class ReferencedKnowledgeItem(BaseModel):
    knowledge_id: UUID
    item_type: str
    title: str
    category: str
    grade: str = ""
    subject: str = ""
    objection: str = ""
    talking_points: str = ""
    script: str = ""
    source_file: str = ""
    tags: list[str] = Field(default_factory=list)
    is_active: bool = True


class AISuggestionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    suggestion_id: UUID
    followup_id: UUID
    customer_id: UUID
    suggestion_type: AISuggestionType
    conflict_warning: str | None = None
    strategy_direction: str | None = None
    recommended_script: str | None = None
    confidence_feedback: str | None = None
    knowledge_tip: str | None = None
    model_provider: str | None = None
    model_name: str | None = None
    prompt_version: str | None = None
    latency_ms: int | None = None
    token_input: int | None = None
    token_output: int | None = None
    raw_json: dict
    referenced_knowledge: list[ReferencedKnowledgeItem] = Field(default_factory=list)
    status: AISuggestionStatus
    created_at: datetime

    @model_validator(mode="after")
    def expose_referenced_knowledge(self) -> "AISuggestionResponse":
        if not self.referenced_knowledge:
            self.referenced_knowledge = [
                ReferencedKnowledgeItem.model_validate(item)
                for item in self.raw_json.get("matched_knowledge", [])
            ]
        return self

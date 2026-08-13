from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.ai_suggestion import AISuggestionStatus, AISuggestionType
from app.models.ai_suggestion_feedback import AISuggestionFeedbackDecision


class AISuggestionFeedbackRequest(BaseModel):
    decision: AISuggestionFeedbackDecision
    reason: str | None = Field(default=None, max_length=300)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str | None) -> str | None:
        normalized = value.strip() if value else None
        return normalized or None


class AISuggestionFeedbackResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    feedback_id: UUID
    suggestion_id: UUID
    customer_id: UUID
    recorded_by: UUID
    decision: AISuggestionFeedbackDecision
    reason: str | None = None
    created_at: datetime
    updated_at: datetime


class AISuggestionPerformanceResponse(BaseModel):
    period_days: int
    scope: str
    suggestion_count: int
    customer_count: int
    model_enhanced_count: int
    fallback_count: int
    usage_guard_count: int
    rule_only_count: int
    feedback_count: int
    feedback_coverage_rate: float
    adopted_count: int
    not_applicable_count: int
    adoption_rate: float
    average_latency_ms: int | None = None
    token_input: int
    token_output: int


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
    feedback: AISuggestionFeedbackResponse | None = None

    @model_validator(mode="after")
    def expose_referenced_knowledge(self) -> "AISuggestionResponse":
        if not self.referenced_knowledge:
            self.referenced_knowledge = [
                ReferencedKnowledgeItem.model_validate(item)
                for item in self.raw_json.get("matched_knowledge", [])
            ]
        return self

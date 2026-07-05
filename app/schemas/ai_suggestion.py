from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.models.ai_suggestion import AISuggestionStatus, AISuggestionType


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
    raw_json: dict
    status: AISuggestionStatus
    created_at: datetime

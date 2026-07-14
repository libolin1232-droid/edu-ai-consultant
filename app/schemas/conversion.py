from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.conversion import ConversionOutcomeStatus


class CustomerConversionOutcomeUpsert(BaseModel):
    status: ConversionOutcomeStatus
    course_name: str | None = Field(default=None, max_length=120)
    deal_amount: float | None = Field(default=None, ge=0)
    lesson_hours: float | None = Field(default=None, ge=0)
    loss_reason: str | None = Field(default=None, max_length=200)
    can_reactivate: bool | None = None
    pause_until: str | None = Field(default=None, max_length=30)
    notes: str | None = None

    @model_validator(mode="after")
    def validate_status_fields(self):
        if self.status == ConversionOutcomeStatus.WON and not self.course_name:
            raise ValueError("成交时请填写课程或产品名称。")
        if self.status == ConversionOutcomeStatus.LOST and not self.loss_reason:
            raise ValueError("流失时请填写流失原因。")
        return self


class CustomerConversionOutcomeResponse(CustomerConversionOutcomeUpsert):
    model_config = ConfigDict(from_attributes=True)

    outcome_id: UUID
    customer_id: UUID
    recorded_by: UUID
    created_at: datetime
    updated_at: datetime

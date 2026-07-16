from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.conversion import ConversionOutcomeStatus


class CustomerConversionOutcomeFields(BaseModel):
    status: ConversionOutcomeStatus
    course_name: str | None = Field(default=None, max_length=120)
    deal_amount: float | None = Field(default=None, ge=0)
    lesson_hours: float | None = Field(default=None, ge=0)
    loss_reason: str | None = Field(default=None, max_length=200)
    can_reactivate: bool | None = None
    pause_until: str | None = Field(default=None, max_length=30)
    notes: str | None = None


class CustomerConversionOutcomeUpsert(CustomerConversionOutcomeFields):

    @model_validator(mode="after")
    def validate_status_fields(self):
        if self.status == ConversionOutcomeStatus.WON and not self.course_name:
            raise ValueError("成交时请填写课程或产品名称。")
        if self.status == ConversionOutcomeStatus.LOST and not self.loss_reason:
            raise ValueError("流失时请填写流失原因。")
        if self.status == ConversionOutcomeStatus.PAUSED:
            if not self.pause_until:
                raise ValueError("暂缓跟进时请填写建议恢复日期。")
            try:
                date.fromisoformat(self.pause_until)
            except ValueError as exc:
                raise ValueError("建议恢复日期格式无效，请重新选择日期。") from exc
        return self


class CustomerConversionOutcomeResponse(CustomerConversionOutcomeFields):
    model_config = ConfigDict(from_attributes=True)

    outcome_id: UUID
    customer_id: UUID
    recorded_by: UUID
    created_at: datetime
    updated_at: datetime

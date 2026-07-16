from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.conversion import ConversionOutcomeStatus
from app.models.customer import CustomerStage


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


class CustomerLostReactivationRequest(BaseModel):
    to_stage: CustomerStage = CustomerStage.FIRST_CONTACT
    reason: str = Field(min_length=2, max_length=300)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("请填写重新激活原因。")
        return value

    @model_validator(mode="after")
    def validate_target_stage(self):
        if self.to_stage not in {CustomerStage.FIRST_CONTACT, CustomerStage.CONTACTED_WAIT_INVITE}:
            raise ValueError("重新激活只能恢复到首次接触或待邀约阶段。")
        return self


class CustomerConversionOutcomeHistoryResponse(CustomerConversionOutcomeFields):
    model_config = ConfigDict(from_attributes=True)

    history_id: UUID
    original_outcome_id: UUID
    customer_id: UUID
    recorded_by: UUID
    outcome_created_at: datetime
    outcome_updated_at: datetime
    reactivated_by: UUID
    reactivated_to_stage: str
    reactivation_reason: str
    reactivated_at: datetime

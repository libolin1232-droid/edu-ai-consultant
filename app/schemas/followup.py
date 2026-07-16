from datetime import datetime, timezone
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from app.models.customer import CustomerStage
from app.models.followup import (
    FollowupChannel,
    FollowupResultStatus,
    InvalidReason,
    PrimaryObjection,
    TrustLevel,
)


class FollowupBase(BaseModel):
    customer_id: UUID
    followup_time: datetime
    channel: FollowupChannel
    is_valid_contact: bool
    invalid_reason: InvalidReason | None = None
    stage_at_followup: CustomerStage
    surface_feedback: str
    primary_objection: PrimaryObjection
    secondary_objection: PrimaryObjection | None = None
    guessed_real_reason: str | None = None
    willing_to_visit: bool | None = None
    willing_to_trial: bool | None = None
    decision_maker_role: str | None = None
    student_problem_summary: str | None = None
    progress_match_status: str | None = None
    need_custom_class: bool | None = None
    trust_in_professionalism: TrustLevel | None = None
    communication_summary: str | None = None
    next_action: str
    next_followup_at: datetime
    result_status: FollowupResultStatus | None = None
    loss_reason: str | None = None
    can_reactivate: bool | None = None
    ai_adopted: bool | None = None
    manual_notes: str | None = None
    raw_input_text: str | None = None

    @model_validator(mode="after")
    def validate_contact_result(self):
        if self.is_valid_contact and self.invalid_reason is not None:
            raise ValueError("有效沟通不能填写无效原因。")
        if not self.is_valid_contact and self.invalid_reason is None:
            raise ValueError("无效沟通必须填写无效原因。")
        if self.is_valid_contact and self.stage_at_followup in {
            CustomerStage.LOST,
            CustomerStage.PAUSED,
        }:
            raise ValueError("流失或暂缓请通过客户结果登记完成。")
        return self


class FollowupCreate(FollowupBase):
    pass


class FollowupUpdate(BaseModel):
    followup_time: datetime | None = None
    channel: FollowupChannel | None = None
    is_valid_contact: bool | None = None
    invalid_reason: InvalidReason | None = None
    stage_at_followup: CustomerStage | None = None
    surface_feedback: str | None = None
    primary_objection: PrimaryObjection | None = None
    secondary_objection: PrimaryObjection | None = None
    guessed_real_reason: str | None = None
    willing_to_visit: bool | None = None
    willing_to_trial: bool | None = None
    decision_maker_role: str | None = None
    student_problem_summary: str | None = None
    progress_match_status: str | None = None
    need_custom_class: bool | None = None
    trust_in_professionalism: TrustLevel | None = None
    communication_summary: str | None = None
    next_action: str | None = None
    next_followup_at: datetime | None = None
    result_status: FollowupResultStatus | None = None
    loss_reason: str | None = None
    can_reactivate: bool | None = None
    ai_adopted: bool | None = None
    manual_notes: str | None = None
    raw_input_text: str | None = None


class FollowupResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    followup_id: UUID
    customer_id: UUID
    consultant_id: UUID
    followup_time: datetime
    channel: FollowupChannel
    is_valid_contact: bool
    invalid_reason: InvalidReason | None = None
    stage_at_followup: CustomerStage
    surface_feedback: str
    primary_objection: PrimaryObjection
    secondary_objection: PrimaryObjection | None = None
    guessed_real_reason: str | None = None
    willing_to_visit: bool | None = None
    willing_to_trial: bool | None = None
    decision_maker_role: str | None = None
    student_problem_summary: str | None = None
    progress_match_status: str | None = None
    need_custom_class: bool | None = None
    trust_in_professionalism: TrustLevel | None = None
    communication_summary: str | None = None
    next_action: str
    next_followup_at: datetime
    result_status: FollowupResultStatus | None = None
    loss_reason: str | None = None
    can_reactivate: bool | None = None
    ai_adopted: bool | None = None
    manual_notes: str | None = None
    raw_input_text: str | None = None
    created_at: datetime
    updated_at: datetime

    @field_validator("followup_time", "next_followup_at", "created_at", "updated_at")
    @classmethod
    def restore_utc_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value


class FollowupParseRequest(BaseModel):
    raw_input_text: str


class FollowupParseResponse(BaseModel):
    parsed_result: dict[str, str | bool | None]
    missing_fields: list[str]


class TodayPriorityResponse(BaseModel):
    task_id: str
    task_type: str
    customer_id: UUID
    parent_name: str
    student_name: str | None = None
    student_grade: str
    intent_subject: str
    phone: str
    current_school: str | None = None
    current_stage: CustomerStage
    followup_id: UUID | None = None
    next_followup_at: datetime | None = None
    next_action: str
    last_objection: PrimaryObjection | None = None
    last_summary: str | None = None
    target: str
    is_overdue: bool
    created_at: datetime

    @field_validator("next_followup_at", "created_at")
    @classmethod
    def restore_priority_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value

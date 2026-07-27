from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.customer import CustomerStage, LeadSource

TargetCourseType = Literal["group_class", "one_to_one", "undecided"]


class CustomerBase(BaseModel):
    parent_name: str
    student_name: str | None = None
    student_grade: str
    intent_subject: str
    target_course_type: TargetCourseType | None = None
    lead_source: LeadSource
    phone: str
    wechat_id: str | None = None
    campus_name: str | None = None
    distance_km: float | None = None
    current_school: str | None = None
    current_score_level: str | None = None
    current_learning_status: str | None = None
    has_previous_tutoring: bool = False
    is_learning_elsewhere: bool = False


class CustomerCreate(CustomerBase):
    owner_id: UUID | None = None


class CustomerUpdate(BaseModel):
    parent_name: str | None = None
    student_name: str | None = None
    student_grade: str | None = None
    intent_subject: str | None = None
    target_course_type: TargetCourseType | None = None
    phone: str | None = None
    wechat_id: str | None = None
    campus_name: str | None = None
    distance_km: float | None = None
    current_school: str | None = None
    current_score_level: str | None = None
    current_learning_status: str | None = None
    has_previous_tutoring: bool | None = None
    is_learning_elsewhere: bool | None = None
    current_stage: CustomerStage | None = None


class CustomerStageTransitionRequest(BaseModel):
    to_stage: CustomerStage
    reason: str | None = None


class CustomerOwnerTransferRequest(BaseModel):
    to_owner_id: UUID
    reason: str = Field(min_length=2, max_length=300)


class CustomerOwnerBulkTransferRequest(CustomerOwnerTransferRequest):
    customer_ids: list[UUID] = Field(min_length=1, max_length=100)


class CustomerOwnerTransferResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    transfer_id: UUID
    customer_id: UUID
    from_owner_id: UUID
    to_owner_id: UUID
    changed_by: UUID
    reason: str
    transferred_at: datetime


class CustomerOwnerBulkTransferResponse(BaseModel):
    transferred_count: int
    customer_ids: list[UUID]
    transfers: list[CustomerOwnerTransferResponse]


class CustomerListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    customer_id: UUID
    parent_name: str
    student_name: str | None = None
    student_grade: str
    intent_subject: str
    target_course_type: TargetCourseType | None = None
    lead_source: LeadSource
    phone: str
    current_school: str | None = None
    current_score_level: str | None = None
    distance_km: float | None = None
    current_stage: CustomerStage
    owner_id: UUID
    pool_manager_id: UUID | None = None
    can_edit: bool = False
    can_assign: bool = False
    last_followup_at: datetime | None = None
    next_followup_at: datetime | None = None
    last_followup_id: UUID | None = None
    last_objection: str | None = None
    created_at: datetime
    updated_at: datetime


class CustomerResponse(CustomerListItem):
    student_name: str | None = None
    wechat_id: str | None = None
    campus_name: str | None = None
    distance_km: float | None = None
    current_school: str | None = None
    current_score_level: str | None = None
    current_learning_status: str | None = None
    has_previous_tutoring: bool
    is_learning_elsewhere: bool


class CustomerProfileMissingField(BaseModel):
    field: str
    label: str
    reason: str


class CustomerProfileCompletenessResponse(BaseModel):
    customer_id: UUID
    customer_stage: CustomerStage
    required_count: int
    completed_count: int
    missing_count: int
    completion_rate: float
    profile_status: str
    missing_fields: list[CustomerProfileMissingField]


class CustomerFeatureReadinessMissingField(BaseModel):
    field: str
    label: str


class CustomerFeatureReadinessResponse(BaseModel):
    customer_id: UUID
    knowledge_ready: bool
    personalized_advice_ready: bool
    has_valid_followup: bool
    missing_profile_fields: list[CustomerFeatureReadinessMissingField] = Field(default_factory=list)
    message: str
    next_action: str

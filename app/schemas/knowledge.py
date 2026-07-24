from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.knowledge import (
    KnowledgeImportBatchStatus,
    KnowledgeItemType,
    KnowledgeReviewStatus,
)
from app.models.knowledge_usage import KnowledgeUsageEventType


class KnowledgeItemBase(BaseModel):
    item_type: KnowledgeItemType
    title: str = Field(min_length=1, max_length=200)
    category: str = Field(min_length=1, max_length=80)
    scenario: str | None = None
    stage: str | None = None
    objection: str | None = None
    grade: str | None = None
    subject: str | None = None
    school_name: str | None = None
    topic: str | None = None
    parent_expression: str | None = None
    real_reason: str | None = None
    wrong_way: str | None = None
    strategy: str | None = None
    script: str | None = None
    next_action: str | None = None
    confidence_feedback: str | None = None
    content: str | None = None
    talking_points: str | None = None
    diagnostic_questions: str | None = None
    recommended_action: str | None = None
    source_file: str | None = None
    tags: list[str] = Field(default_factory=list)
    priority: str = "P1"
    is_active: bool = True


class KnowledgeItemCreate(KnowledgeItemBase):
    pass


class KnowledgeItemUpdate(BaseModel):
    item_type: KnowledgeItemType | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    category: str | None = Field(default=None, min_length=1, max_length=80)
    scenario: str | None = None
    stage: str | None = None
    objection: str | None = None
    grade: str | None = None
    subject: str | None = None
    school_name: str | None = None
    topic: str | None = None
    parent_expression: str | None = None
    real_reason: str | None = None
    wrong_way: str | None = None
    strategy: str | None = None
    script: str | None = None
    next_action: str | None = None
    confidence_feedback: str | None = None
    content: str | None = None
    talking_points: str | None = None
    diagnostic_questions: str | None = None
    recommended_action: str | None = None
    source_file: str | None = None
    tags: list[str] | None = None
    priority: str | None = None
    is_active: bool | None = None


class KnowledgeRecommendationRequest(BaseModel):
    customer_id: UUID | None = None
    followup_id: UUID | None = None
    grade: str | None = None
    subject: str | None = None
    school_name: str | None = None
    objection: str | None = None
    keyword: str | None = None
    limit: int = Field(default=6, ge=1, le=20)


class KnowledgeItemResponse(KnowledgeItemBase):
    model_config = ConfigDict(from_attributes=True)

    knowledge_id: UUID
    review_status: KnowledgeReviewStatus
    import_batch_id: UUID | None = None
    review_notes: str | None = None
    reviewed_by: UUID | None = None
    reviewed_at: datetime | None = None
    published_by: UUID | None = None
    published_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class KnowledgeItemVersionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    version_id: UUID
    knowledge_id: UUID
    version_number: int
    change_type: str
    changed_by: UUID
    snapshot: dict
    change_notes: str | None = None
    created_at: datetime


class KnowledgeVersionRestoreRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=300)


class KnowledgeVersionRestoreResponse(BaseModel):
    restored_from_version: int
    new_version_number: int
    item: KnowledgeItemResponse


class KnowledgeRecommendationResponse(BaseModel):
    items: list[KnowledgeItemResponse]
    ready: bool = True
    message: str | None = None
    missing_requirements: list[str] = Field(default_factory=list)


class KnowledgeImportPreviewItem(BaseModel):
    title: str
    item_type: KnowledgeItemType | None = None
    category: str
    source_file: str | None = None
    priority: str = "P1"
    status: str
    reason: str
    warnings: list[str] = Field(default_factory=list)


class KnowledgeImportPreviewResponse(BaseModel):
    total: int
    create_count: int
    skip_count: int
    invalid_count: int = 0
    warning_count: int = 0
    items: list[KnowledgeImportPreviewItem]


class KnowledgeImportApplyResponse(BaseModel):
    batch_id: UUID | None = None
    created: int
    skipped: int
    total: int


class KnowledgeReviewDecisionRequest(BaseModel):
    decision: str
    notes: str | None = Field(default=None, max_length=1000)


class KnowledgePublishRequest(BaseModel):
    knowledge_ids: list[UUID] = Field(default_factory=list)
    batch_id: UUID | None = None


class KnowledgeReviewSummary(BaseModel):
    pending_review: int = 0
    changes_requested: int = 0
    approved: int = 0
    published: int = 0
    rejected: int = 0


class KnowledgeReviewQueueResponse(BaseModel):
    summary: KnowledgeReviewSummary
    items: list[KnowledgeItemResponse]


class KnowledgePublishResponse(BaseModel):
    published: int
    skipped: int


class KnowledgeImportBatchResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    batch_id: UUID
    source_type: str
    source_name: str
    status: KnowledgeImportBatchStatus
    total_count: int
    created_count: int
    skipped_count: int
    imported_by: UUID
    published_by: UUID | None = None
    published_at: datetime | None = None
    reverted_by: UUID | None = None
    reverted_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class KnowledgeBatchRevertResponse(BaseModel):
    batch_id: UUID
    archived: int
    status: KnowledgeImportBatchStatus


class KnowledgeSchoolGapItem(BaseModel):
    school_name: str
    customer_count: int
    has_knowledge: bool


class KnowledgeObjectionGapItem(BaseModel):
    objection: str
    followup_count: int
    has_knowledge: bool


class KnowledgeGapResponse(BaseModel):
    school_gaps: list[KnowledgeSchoolGapItem]
    objection_gaps: list[KnowledgeObjectionGapItem]


class KnowledgeUsageEventCreate(BaseModel):
    event_type: KnowledgeUsageEventType
    customer_id: UUID | None = None
    followup_id: UUID | None = None
    suggestion_id: UUID | None = None


class KnowledgeUsageEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    event_id: UUID
    knowledge_id: UUID
    event_type: KnowledgeUsageEventType
    customer_id: UUID | None = None
    followup_id: UUID | None = None
    suggestion_id: UUID | None = None
    recorded_by: UUID
    created_at: datetime


class KnowledgeUsageSummaryItem(BaseModel):
    knowledge_id: UUID
    copied_count: int = 0
    adopted_count: int = 0


class KnowledgeUsageSummaryResponse(BaseModel):
    items: list[KnowledgeUsageSummaryItem]


class KnowledgeEffectivenessItem(BaseModel):
    knowledge_id: UUID
    title: str
    item_type: KnowledgeItemType
    category: str
    is_active: bool = True
    copied_count: int = 0
    adopted_count: int = 0
    usage_customer_count: int = 0
    adopted_customer_count: int = 0
    outcome_customer_count: int = 0
    won_customer_count: int = 0
    lost_customer_count: int = 0
    paused_customer_count: int = 0
    won_rate: float = 0
    attributed_deal_amount: float = 0
    sample_sufficient: bool = False
    performance_label: str = "observe_more"


class KnowledgeEffectivenessResponse(BaseModel):
    period_key: str
    start_at: datetime | None = None
    end_at: datetime
    min_sample_size: int
    total_events: int
    copied_events: int
    adopted_events: int
    used_knowledge_count: int
    usage_customer_count: int
    outcome_customer_count: int
    won_customer_count: int
    lost_customer_count: int
    paused_customer_count: int
    attributed_deal_amount: float
    insufficient_sample_item_count: int
    high_value_item_count: int
    low_conversion_item_count: int
    items: list[KnowledgeEffectivenessItem]


class KnowledgeEffectivenessSummary(BaseModel):
    total_events: int = 0
    adopted_events: int = 0
    used_knowledge_count: int = 0
    usage_customer_count: int = 0
    outcome_customer_count: int = 0
    won_customer_count: int = 0
    lost_customer_count: int = 0
    attributed_deal_amount: float = 0


class ConsultantKnowledgePerformanceItem(BaseModel):
    consultant_id: UUID
    consultant_name: str
    total_events: int = 0
    copied_events: int = 0
    adopted_events: int = 0
    adoption_rate: float = 0
    used_knowledge_count: int = 0
    usage_customer_count: int = 0
    outcome_customer_count: int = 0
    won_customer_count: int = 0
    won_rate: float = 0
    sample_sufficient: bool = False
    performance_label: str = "no_activity"


class ConsultantKnowledgePerformanceResponse(BaseModel):
    period_key: str
    start_at: datetime | None = None
    end_at: datetime
    total_events: int
    copied_events: int
    adopted_events: int
    adoption_rate: float
    items: list[ConsultantKnowledgePerformanceItem]

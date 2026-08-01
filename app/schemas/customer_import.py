from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.customer_import import CustomerImportBatchStatus, CustomerImportRecordStatus


class CustomerImportPreviewItem(BaseModel):
    row_number: int
    status: str
    reason: str
    warnings: list[str] = Field(default_factory=list)
    parent_name: str | None = None
    student_name: str | None = None
    phone: str | None = None
    student_grade: str | None = None
    intent_subject: str | None = None
    current_school: str | None = None
    lead_source: str | None = None
    historical_followup_count: int = 0


class CustomerImportPreviewResponse(BaseModel):
    total: int
    create_count: int
    skip_count: int
    invalid_count: int
    warning_count: int
    historical_followup_count: int = 0
    undated_historical_followup_count: int = 0
    displayed_count: int
    headers: list[str]
    detected_mapping: dict[str, str]
    unmapped_headers: list[str]
    preview_token: str
    items: list[CustomerImportPreviewItem]


class CustomerImportLocalColumnProfile(BaseModel):
    column_id: str
    source_header: str
    safe_header: str
    inferred_kind: str
    sensitivity: str


class CustomerImportPrivacyPreviewResponse(BaseModel):
    row_count: int
    column_count: int
    high_sensitivity_count: int
    raw_values_included: bool
    external_send_ready: bool
    local_columns: list[CustomerImportLocalColumnProfile]
    ai_payload: dict


class CustomerImportAIMappingSuggestion(BaseModel):
    column_id: str
    source_header: str
    target_field: str | None = None
    confidence: float
    reason: str
    uncertain: bool
    applied: bool
    source: str


class CustomerImportAIMappingResponse(BaseModel):
    model_attempted: bool
    model_enhanced: bool
    model_provider: str | None = None
    model_name: str | None = None
    fallback_reason: str | None = None
    table_structure: str
    structure_reason: str
    detected_mapping: dict[str, str]
    suggestions: list[CustomerImportAIMappingSuggestion]
    warnings: list[str] = Field(default_factory=list)
    latency_ms: int | None = None
    token_input: int | None = None
    token_output: int | None = None


class CustomerImportApplyResponse(CustomerImportPreviewResponse):
    batch_id: UUID | None = None


class CustomerImportBatchResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    batch_id: UUID
    source_type: str
    source_name: str
    status: CustomerImportBatchStatus
    total_count: int
    created_count: int
    skipped_count: int
    invalid_count: int
    warning_count: int
    reverted_count: int
    retained_count: int
    imported_by: UUID
    importer_name: str | None = None
    owner_id: UUID
    owner_name: str | None = None
    reverted_by: UUID | None = None
    created_at: datetime
    updated_at: datetime


class CustomerImportRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    record_id: UUID
    batch_id: UUID
    row_number: int
    status: CustomerImportRecordStatus
    customer_id: UUID | None
    reason: str
    warnings: list[str]
    created_at: datetime
    updated_at: datetime


class CustomerImportRevertResponse(BaseModel):
    batch_id: UUID
    status: CustomerImportBatchStatus
    reverted: int
    retained: int
    retained_customer_ids: list[UUID] = Field(default_factory=list)


class CustomerImportedFollowupResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    imported_followup_id: UUID
    batch_id: UUID
    customer_id: UUID
    consultant_id: UUID
    consultant_name: str | None = None
    source_row: int
    source_column: int
    sequence: int
    occurred_at: datetime | None
    date_accuracy: str
    content: str
    created_at: datetime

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


class CustomerImportPreviewResponse(BaseModel):
    total: int
    create_count: int
    skip_count: int
    invalid_count: int
    warning_count: int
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

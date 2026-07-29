from datetime import datetime
from typing import Literal, TypeAlias
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


BitableCellValue: TypeAlias = str | int | bool | dict[str, str] | None


class BitableFieldSpec(BaseModel):
    field_name: str
    type: int
    description: str


class BitableProjectionTable(BaseModel):
    key: str
    name: str
    primary_field: str
    fields: list[BitableFieldSpec]
    records: list[dict[str, BitableCellValue]]


class BitableProjectionPreview(BaseModel):
    source_of_truth: str
    writeback_enabled: bool
    visibility_scope: str
    excluded_fields: list[str]
    tables: list[BitableProjectionTable]


class BitableSetupRequest(BaseModel):
    confirm_live: bool = False
    existing_app_token: str | None = Field(default=None, min_length=1, max_length=100)
    share_with_current_user: bool = True


class BitableRefreshRequest(BaseModel):
    confirm_live: bool = False
    data_mode: Literal["synthetic", "workspace_projection"] = "synthetic"
    confirm_masked_projection: bool = False


class BitableTableSyncResult(BaseModel):
    key: str
    name: str
    table_id: str
    created: int = 0
    updated: int = 0
    deleted: int = 0
    total: int = 0


class BitableBindingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    binding_id: UUID
    status: str
    app_url: str
    customer_table_id: str | None = None
    appointment_table_id: str | None = None
    task_table_id: str | None = None
    last_synced_at: datetime | None = None
    error_message: str | None = None


class BitableConfigResponse(BaseModel):
    mode: str
    credentials_configured: bool
    live_ready: bool
    bound: bool
    binding: BitableBindingResponse | None = None


class BitableSyncResponse(BaseModel):
    mode: str
    data_mode: Literal["synthetic", "workspace_projection"]
    source_of_truth: str
    writeback_enabled: bool
    app_url: str
    tables: list[BitableTableSyncResult]

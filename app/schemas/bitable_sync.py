from typing import TypeAlias

from pydantic import BaseModel


BitableCellValue: TypeAlias = str | int | bool | None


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

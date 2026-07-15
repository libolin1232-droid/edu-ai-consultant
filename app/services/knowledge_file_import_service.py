import csv
import io
import re
from zipfile import BadZipFile
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.knowledge import KnowledgeItemType
from app.services.knowledge_import_common import (
    apply_pending_import,
    build_import_preview,
    classify_import_payloads,
)


MAX_IMPORT_BYTES = 5 * 1024 * 1024
SUPPORTED_SUFFIXES = {".md", ".csv", ".xlsx"}
FIELD_ALIASES = {
    "类型": "item_type",
    "标题": "title",
    "分类": "category",
    "场景": "scenario",
    "阶段": "stage",
    "抗拒点": "objection",
    "年级": "grade",
    "科目": "subject",
    "学校": "school_name",
    "主题": "topic",
    "家长表达": "parent_expression",
    "真实原因": "real_reason",
    "错误应对": "wrong_way",
    "策略": "strategy",
    "话术": "script",
    "下一步动作": "next_action",
    "信心反馈": "confidence_feedback",
    "正文": "content",
    "沟通要点": "talking_points",
    "诊断问题": "diagnostic_questions",
    "推荐动作": "recommended_action",
    "来源": "source_file",
    "标签": "tags",
    "优先级": "priority",
}
TYPE_ALIASES = {
    "销售转化": KnowledgeItemType.SALES,
    "销售话术": KnowledgeItemType.SALES,
    "学科知识": KnowledgeItemType.SUBJECT,
    "学生心理": KnowledgeItemType.STUDENT_PSYCHOLOGY,
    "学校信息": KnowledgeItemType.SCHOOL_INFO,
    "启发案例": KnowledgeItemType.INSPIRATION_CASE,
}
CONTENT_FIELDS = {
    "content",
    "strategy",
    "script",
    "talking_points",
    "diagnostic_questions",
    "recommended_action",
}
MODEL_FIELDS = {
    "item_type",
    "title",
    "category",
    "scenario",
    "stage",
    "objection",
    "grade",
    "subject",
    "school_name",
    "topic",
    "parent_expression",
    "real_reason",
    "wrong_way",
    "strategy",
    "script",
    "next_action",
    "confidence_feedback",
    "content",
    "talking_points",
    "diagnostic_questions",
    "recommended_action",
    "source_file",
    "tags",
    "priority",
}


def _clean_key(value: Any) -> str:
    key = str(value or "").strip()
    return FIELD_ALIASES.get(key, key.lower())


def _clean_value(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _parse_markdown(content: bytes) -> list[dict[str, Any]]:
    text = content.decode("utf-8-sig")
    blocks = re.findall(r"```(?:text)?\s*(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
    if not blocks:
        blocks = re.split(r"\n\s*---+\s*\n", text)
    rows = []
    for block in blocks:
        row = {}
        for raw_line in block.splitlines():
            line = raw_line.strip().lstrip("- ")
            separator = "：" if "：" in line else ":" if ":" in line else None
            if not separator:
                continue
            key, value = line.split(separator, 1)
            row[_clean_key(key)] = _clean_value(value)
        if row:
            rows.append(row)
    return rows


def _parse_csv(content: bytes) -> list[dict[str, Any]]:
    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig")))
    return [
        {_clean_key(key): _clean_value(value) for key, value in row.items() if key}
        for row in reader
    ]


def _parse_xlsx(content: bytes) -> list[dict[str, Any]]:
    from openpyxl import load_workbook
    from openpyxl.utils.exceptions import InvalidFileException

    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except (BadZipFile, InvalidFileException, KeyError, OSError) as exc:
        raise ValueError("Excel 文件损坏或格式无法识别。") from exc
    worksheet = workbook.active
    rows = worksheet.iter_rows(values_only=True)
    headers = [_clean_key(value) for value in next(rows, [])]
    return [
        {header: _clean_value(value) for header, value in zip(headers, values) if header}
        for values in rows
        if any(value is not None and str(value).strip() for value in values)
    ]


def parse_import_file(file_name: str, content: bytes) -> list[dict[str, Any]]:
    suffix = Path(file_name).suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ValueError("仅支持 Markdown、CSV 和 Excel（.xlsx）文件。")
    if not content:
        raise ValueError("上传文件为空。")
    if len(content) > MAX_IMPORT_BYTES:
        raise ValueError("上传文件不能超过 5 MB。")
    if suffix == ".md":
        return _parse_markdown(content)
    if suffix == ".csv":
        return _parse_csv(content)
    return _parse_xlsx(content)


def _normalize_type(value: str | None) -> KnowledgeItemType | None:
    if not value:
        return None
    if value in TYPE_ALIASES:
        return TYPE_ALIASES[value]
    try:
        return KnowledgeItemType(value)
    except ValueError:
        return None


def _tags(value: str | list[str] | None) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()][:20]
    return [item.strip() for item in re.split(r"[,，、]", value or "") if item.strip()][:20]


def normalize_rows(file_name: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    payloads = []
    for row in rows:
        payload = {key: value for key, value in row.items() if key in MODEL_FIELDS}
        payload["_source_missing"] = not bool(_clean_value(payload.get("source_file")))
        payload["item_type"] = _normalize_type(_clean_value(payload.get("item_type")))
        payload["title"] = _clean_value(payload.get("title"))
        payload["category"] = _clean_value(payload.get("category"))
        payload["priority"] = _clean_value(payload.get("priority")) or "P1"
        payload["source_file"] = _clean_value(payload.get("source_file")) or file_name
        payload["tags"] = _tags(payload.get("tags"))
        payloads.append(payload)
    return payloads


def _validation_reason(payload: dict[str, Any]) -> str | None:
    if not payload.get("title"):
        return "缺少标题"
    if not payload.get("item_type"):
        return "知识类型无效或未填写"
    if not payload.get("category"):
        return "缺少分类"
    if not any(_clean_value(payload.get(field)) for field in CONTENT_FIELDS):
        return "缺少正文、策略、话术、沟通要点或诊断问题"
    if payload.get("priority") not in {"P0", "P1", "P2"}:
        return "优先级只能是 P0、P1 或 P2"
    return None


def preview_file_import(db: Session, file_name: str, content: bytes) -> dict[str, Any]:
    payloads = normalize_rows(file_name, parse_import_file(file_name, content))
    return build_import_preview(classify_import_payloads(db, payloads, _validation_reason))


def apply_file_import(db: Session, file_name: str, content: bytes, imported_by: UUID) -> dict[str, Any]:
    payloads = normalize_rows(file_name, parse_import_file(file_name, content))
    return apply_pending_import(
        db=db,
        classified=classify_import_payloads(db, payloads, _validation_reason),
        imported_by=imported_by,
        source_type=Path(file_name).suffix.lower().lstrip("."),
        source_name=file_name,
    )

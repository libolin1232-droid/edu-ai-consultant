import csv
import io
import re
from zipfile import BadZipFile
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.knowledge import KnowledgeImportBatch, KnowledgeItem, KnowledgeItemType, KnowledgeReviewStatus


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
        payload["item_type"] = _normalize_type(_clean_value(payload.get("item_type")))
        payload["title"] = _clean_value(payload.get("title"))
        payload["category"] = _clean_value(payload.get("category"))
        payload["priority"] = _clean_value(payload.get("priority")) or "P1"
        payload["source_file"] = _clean_value(payload.get("source_file")) or file_name
        payload["tags"] = _tags(payload.get("tags"))
        payloads.append(payload)
    return payloads


def _existing_item(db: Session, payload: dict[str, Any]) -> KnowledgeItem | None:
    if not payload.get("title") or not payload.get("item_type"):
        return None
    return db.scalar(
        select(KnowledgeItem).where(
            KnowledgeItem.title == payload["title"],
            KnowledgeItem.item_type == payload["item_type"],
            KnowledgeItem.is_deleted.is_(False),
        )
    )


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
    items = []
    create_count = skip_count = invalid_count = 0
    seen_keys: set[tuple[KnowledgeItemType, str]] = set()
    for index, payload in enumerate(payloads, start=2):
        invalid_reason = _validation_reason(payload)
        existing = _existing_item(db, payload)
        duplicate_key = (payload.get("item_type"), payload.get("title"))
        if invalid_reason:
            status, reason = "invalid", invalid_reason
            invalid_count += 1
        elif existing:
            status, reason = "skip", "同标题、同类型已存在"
            skip_count += 1
        elif duplicate_key in seen_keys:
            status, reason = "skip", "上传文件内存在同标题、同类型重复行"
            skip_count += 1
        else:
            status, reason = "create", "校验通过，可进入待审核区"
            create_count += 1
            seen_keys.add(duplicate_key)
        items.append(
            {
                "title": payload.get("title") or f"第 {index} 行未填写标题",
                "item_type": payload.get("item_type"),
                "category": payload.get("category") or "未分类",
                "source_file": payload.get("source_file"),
                "priority": payload.get("priority") or "P1",
                "status": status,
                "reason": reason,
            }
        )
    return {
        "total": len(items),
        "create_count": create_count,
        "skip_count": skip_count,
        "invalid_count": invalid_count,
        "items": items,
    }


def apply_file_import(db: Session, file_name: str, content: bytes, imported_by: UUID) -> dict[str, Any]:
    payloads = normalize_rows(file_name, parse_import_file(file_name, content))
    valid_payloads = []
    seen_keys: set[tuple[KnowledgeItemType, str]] = set()
    for payload in payloads:
        duplicate_key = (payload.get("item_type"), payload.get("title"))
        if _validation_reason(payload) or _existing_item(db, payload) or duplicate_key in seen_keys:
            continue
        seen_keys.add(duplicate_key)
        valid_payloads.append(payload)
    skipped = len(payloads) - len(valid_payloads)
    if not valid_payloads:
        return {"batch_id": None, "created": 0, "skipped": skipped, "total": len(payloads)}
    batch = KnowledgeImportBatch(
        source_type=Path(file_name).suffix.lower().lstrip("."),
        source_name=file_name,
        total_count=len(payloads),
        created_count=len(valid_payloads),
        skipped_count=skipped,
        imported_by=imported_by,
    )
    db.add(batch)
    db.flush()
    for payload in valid_payloads:
        db.add(
            KnowledgeItem(
                **payload,
                review_status=KnowledgeReviewStatus.PENDING_REVIEW,
                import_batch_id=batch.batch_id,
                is_active=False,
            )
        )
    db.commit()
    return {
        "batch_id": batch.batch_id,
        "created": len(valid_payloads),
        "skipped": skipped,
        "total": len(payloads),
    }

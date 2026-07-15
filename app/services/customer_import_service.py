import csv
import base64
import hashlib
import hmac
import io
import json
import re
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID
from zipfile import BadZipFile

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.ai_suggestion import AISuggestion
from app.models.appointment import CustomerAppointment
from app.models.conversion import CustomerConversionOutcome
from app.models.customer import Customer, CustomerStage, CustomerStageLog, LeadSource
from app.models.customer_import import (
    CustomerImportBatch,
    CustomerImportBatchStatus,
    CustomerImportRecord,
    CustomerImportRecordStatus,
    CustomerImportedFollowup,
)
from app.models.followup import CustomerFollowup
from app.models.knowledge_usage import KnowledgeUsageEvent
from app.models.manual_task import ManualTask
from app.models.task_resolution import CustomerTaskResolution
from app.services.system_service import add_audit_log

MAX_IMPORT_BYTES = 5 * 1024 * 1024
MAX_IMPORT_ROWS = 2000
MAX_PREVIEW_ITEMS = 300
PREVIEW_TOKEN_TTL_SECONDS = 30 * 60
DEFAULT_HISTORY_START_YEAR = 2025
SUPPORTED_SUFFIXES = {".csv", ".xlsx"}

IMPORT_FIELDS = {
    "parent_name",
    "student_name",
    "phone",
    "student_grade",
    "intent_subject",
    "lead_source",
    "wechat_id",
    "campus_name",
    "distance_km",
    "current_school",
    "current_score_level",
    "current_learning_status",
    "has_previous_tutoring",
    "is_learning_elsewhere",
}

FIELD_ALIAS_GROUPS = {
    "parent_name": ["家长姓名", "家长", "家长名字", "联系人", "联系人姓名", "家长称呼"],
    "student_name": ["学生姓名", "学生", "学员姓名", "学员", "孩子姓名", "孩子", "姓名", "客户姓名"],
    "phone": ["联系电话", "电话", "手机号", "手机", "家长电话", "联系人电话", "联系方式"],
    "student_grade": ["年级", "学生年级", "学员年级", "就读年级"],
    "intent_subject": ["意向科目", "科目", "学科", "补习科目", "辅导科目", "咨询科目"],
    "lead_source": ["客户来源", "来源", "线索来源", "渠道", "获客渠道"],
    "wechat_id": ["微信号", "微信", "家长微信", "联系微信"],
    "campus_name": ["目标校区", "意向校区", "校区", "所属校区"],
    "distance_km": ["距离", "距离公里", "到校距离", "校区距离"],
    "current_school": ["当前学校", "就读学校", "学校", "学生学校"],
    "current_score_level": ["成绩层级", "当前成绩", "成绩", "分数", "学习水平"],
    "current_learning_status": ["学习现状", "学习情况", "学情", "问题描述", "学生情况"],
    "has_previous_tutoring": ["是否补过课", "补课经历", "有无补课经历", "曾经补课"],
    "is_learning_elsewhere": ["是否在其他机构", "在读机构", "是否在外补习", "其他机构学习"],
}

LEAD_SOURCE_ALIASES = {
    "广告线索": LeadSource.AD_LEAD,
    "广告": LeadSource.AD_LEAD,
    "信息流": LeadSource.AD_LEAD,
    "线上广告": LeadSource.AD_LEAD,
    "到店": LeadSource.WALK_IN,
    "自然到访": LeadSource.WALK_IN,
    "地推": LeadSource.WALK_IN,
    "家长转介绍": LeadSource.PARENT_REFERRAL,
    "家长介绍": LeadSource.PARENT_REFERRAL,
    "学生转介绍": LeadSource.STUDENT_REFERRAL,
    "学生介绍": LeadSource.STUDENT_REFERRAL,
    "校区活动": LeadSource.CAMPUS_EVENT,
    "活动": LeadSource.CAMPUS_EVENT,
    "私域": LeadSource.PRIVATE_DOMAIN,
    "社群": LeadSource.PRIVATE_DOMAIN,
    "其他": LeadSource.OTHER,
}

TEXT_LIMITS = {
    "parent_name": 50,
    "student_name": 50,
    "phone": 30,
    "student_grade": 20,
    "intent_subject": 50,
    "wechat_id": 100,
    "campus_name": 100,
    "current_school": 100,
    "current_score_level": 50,
}

ACTIVITY_MODELS = (
    CustomerFollowup,
    CustomerAppointment,
    ManualTask,
    CustomerConversionOutcome,
    KnowledgeUsageEvent,
    CustomerTaskResolution,
    AISuggestion,
    CustomerStageLog,
)


@dataclass(frozen=True)
class ParsedCustomerTable:
    headers: list[str]
    rows: list[tuple[int, dict[str, Any]]]


def _normalize_header(value: Any) -> str:
    text = str(value or "").strip().lower()
    return re.sub(r"[\s_\-—（）()【】\[\]：:/\\]+", "", text)


FIELD_ALIASES = {
    _normalize_header(alias): field
    for field, aliases in FIELD_ALIAS_GROUPS.items()
    for alias in [field, *aliases]
}


def _clean_cell(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).strip()
    return text or None


def _unique_headers(values: list[Any]) -> list[str]:
    headers: list[str] = []
    counts: dict[str, int] = {}
    for index, value in enumerate(values, start=1):
        base = _clean_cell(value) or f"未命名列{index}"
        counts[base] = counts.get(base, 0) + 1
        headers.append(base if counts[base] == 1 else f"{base}（{counts[base]}）")
    return headers


def _parse_csv(content: bytes) -> ParsedCustomerTable:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("CSV 文件请使用 UTF-8 编码，或另存为 Excel .xlsx 后上传。") from exc
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect=dialect)
    raw_headers = next(reader, [])
    headers = _unique_headers(raw_headers)
    rows = [
        (row_number, {header: _clean_cell(value) for header, value in zip(headers, values)})
        for row_number, values in enumerate(reader, start=2)
        if any(_clean_cell(value) for value in values)
    ]
    return ParsedCustomerTable(headers=headers, rows=rows)


def _parse_xlsx(content: bytes) -> ParsedCustomerTable:
    from openpyxl import load_workbook
    from openpyxl.utils.exceptions import InvalidFileException

    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except (BadZipFile, InvalidFileException, KeyError, OSError) as exc:
        raise ValueError("Excel 文件损坏或格式无法识别。") from exc
    worksheet = workbook.active
    values = worksheet.iter_rows(values_only=True)
    headers = _unique_headers(list(next(values, [])))
    rows = [
        (row_number, {header: _clean_cell(value) for header, value in zip(headers, row)})
        for row_number, row in enumerate(values, start=2)
        if any(_clean_cell(value) for value in row)
    ]
    workbook.close()
    return ParsedCustomerTable(headers=headers, rows=rows)


def parse_customer_import_file(file_name: str, content: bytes) -> ParsedCustomerTable:
    suffix = Path(file_name).suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ValueError("仅支持 CSV 和 Excel（.xlsx）文件。")
    if not content:
        raise ValueError("上传文件为空。")
    if len(content) > MAX_IMPORT_BYTES:
        raise ValueError("上传文件不能超过 5 MB。")
    table = _parse_csv(content) if suffix == ".csv" else _parse_xlsx(content)
    if not table.headers or not table.rows:
        raise ValueError("文件中没有可读取的客户数据行。")
    if len(table.rows) > MAX_IMPORT_ROWS:
        raise ValueError(f"单次最多导入 {MAX_IMPORT_ROWS} 行客户，请拆分文件后重试。")
    return table


def parse_column_mapping(raw_mapping: str | None) -> dict[str, str]:
    if not raw_mapping:
        return {}
    try:
        value = json.loads(raw_mapping)
    except json.JSONDecodeError as exc:
        raise ValueError("字段映射格式无效，请重新预览。") from exc
    if not isinstance(value, dict):
        raise ValueError("字段映射必须是列名与客户字段的对应关系。")
    mapping = {str(header): str(field) if field else "" for header, field in value.items()}
    selected_fields = [field for field in mapping.values() if field]
    if any(field not in IMPORT_FIELDS for field in selected_fields):
        raise ValueError("字段映射中包含不支持的客户字段。")
    if len(selected_fields) != len(set(selected_fields)):
        raise ValueError("同一个客户字段不能同时对应多个 Excel 列。")
    return mapping


def detect_column_mapping(headers: list[str], override: dict[str, str] | None = None) -> dict[str, str]:
    override = override or {}
    if any(header not in headers for header in override):
        raise ValueError("字段映射引用了文件中不存在的列，请重新预览。")
    mapping: dict[str, str] = {}
    used_fields: set[str] = set()
    for header in headers:
        field = override.get(header) if header in override else None
        if header not in override:
            field = FIELD_ALIASES.get(_normalize_header(header))
        if field and field not in used_fields:
            mapping[header] = field
            used_fields.add(field)
    return mapping


def _normalize_phone(value: str | None) -> str | None:
    text = (value or "").strip().lstrip("'")
    text = re.sub(r"[\s\-（）()]", "", text)
    return text or None


def _normalize_bool(value: str | None) -> bool:
    return _normalize_header(value) in {"是", "有", "yes", "true", "1", "在读", "补过"}


def _normalize_lead_source(value: str | None, warnings: list[str]) -> LeadSource:
    if not value:
        warnings.append("客户来源未填写，已归为其他")
        return LeadSource.OTHER
    if value in LEAD_SOURCE_ALIASES:
        return LEAD_SOURCE_ALIASES[value]
    try:
        return LeadSource(value)
    except ValueError:
        warnings.append(f"客户来源“{value}”未识别，已归为其他")
        return LeadSource.OTHER


def _normalize_distance(value: str | None, warnings: list[str]) -> float | None:
    if not value:
        return None
    cleaned = re.sub(r"[^0-9.]", "", value)
    try:
        distance = float(cleaned)
    except ValueError:
        warnings.append("距离无法识别，已留空")
        return None
    if distance < 0 or distance > 9999:
        warnings.append("距离超出合理范围，已留空")
        return None
    return distance


def _mapped_row(row: dict[str, Any], mapping: dict[str, str]) -> dict[str, str | None]:
    return {field: _clean_cell(row.get(header)) for header, field in mapping.items()}


def _normalize_customer_data(mapped: dict[str, str | None]) -> tuple[dict[str, Any], list[str], str | None]:
    warnings: list[str] = []
    student_name = mapped.get("student_name")
    parent_name = mapped.get("parent_name")
    if not parent_name and student_name:
        parent_name = f"{student_name}家长"
        warnings.append("家长姓名未填写，已根据学生姓名生成待核对称呼")
    if not parent_name:
        return {}, warnings, "家长姓名和学生姓名至少填写一项"

    phone = _normalize_phone(mapped.get("phone"))
    if not phone:
        return {}, warnings, "缺少联系电话"
    if len(phone) < 6 or len(phone) > 30:
        return {}, warnings, "联系电话长度无效"

    student_grade = mapped.get("student_grade") or "待补充"
    intent_subject = mapped.get("intent_subject") or "待补充"
    if student_grade == "待补充":
        warnings.append("年级未填写，导入后需要补充")
    if intent_subject == "待补充":
        warnings.append("意向科目未填写，导入后需要补充")

    data: dict[str, Any] = {
        "parent_name": parent_name,
        "student_name": student_name,
        "phone": phone,
        "student_grade": student_grade,
        "intent_subject": intent_subject,
        "lead_source": _normalize_lead_source(mapped.get("lead_source"), warnings),
        "wechat_id": mapped.get("wechat_id"),
        "campus_name": mapped.get("campus_name"),
        "distance_km": _normalize_distance(mapped.get("distance_km"), warnings),
        "current_school": mapped.get("current_school"),
        "current_score_level": mapped.get("current_score_level"),
        "current_learning_status": mapped.get("current_learning_status"),
        "has_previous_tutoring": _normalize_bool(mapped.get("has_previous_tutoring")),
        "is_learning_elsewhere": _normalize_bool(mapped.get("is_learning_elsewhere")),
    }
    for field, limit in TEXT_LIMITS.items():
        value = data.get(field)
        if value and len(str(value)) > limit:
            return data, warnings, f"{field} 内容超过 {limit} 个字符"
    return data, warnings, None


def _identity(customer_data: dict[str, Any]) -> tuple[str, str]:
    phone = _normalize_header(customer_data.get("phone"))
    name = _normalize_header(customer_data.get("student_name") or customer_data.get("parent_name"))
    return phone, name


def classify_customer_rows(
    db: Session,
    table: ParsedCustomerTable,
    mapping: dict[str, str],
    owner_id: UUID,
) -> list[dict[str, Any]]:
    existing_customers = list(
        db.scalars(
            select(Customer).where(
                Customer.owner_id == owner_id,
                Customer.is_deleted.is_(False),
            )
        ).all()
    )
    existing_by_phone: dict[str, list[Customer]] = {}
    for customer in existing_customers:
        existing_by_phone.setdefault(_normalize_header(customer.phone), []).append(customer)

    classified: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    seen_phones: set[str] = set()
    for row_number, row in table.rows:
        data, warnings, error = _normalize_customer_data(_mapped_row(row, mapping))
        if error:
            classified.append(
                {"row_number": row_number, "status": "invalid", "reason": error, "warnings": warnings, "data": data}
            )
            continue

        phone, name = _identity(data)
        existing_matches = existing_by_phone.get(phone, [])
        exact_existing = any(
            _normalize_header(customer.student_name or customer.parent_name) == name
            for customer in existing_matches
        )
        if exact_existing:
            existing_customer = next(
                customer
                for customer in existing_matches
                if _normalize_header(customer.student_name or customer.parent_name) == name
            )
            classified.append(
                {
                    "row_number": row_number,
                    "status": "skip",
                    "reason": "同一负责人客户池中已有相同联系电话和学生/家长",
                    "warnings": warnings,
                    "data": data,
                    "existing_customer_id": existing_customer.customer_id,
                }
            )
            continue
        if (phone, name) in seen:
            classified.append(
                {
                    "row_number": row_number,
                    "status": "skip",
                    "reason": "文件内存在相同联系电话和学生/家长的重复行",
                    "warnings": warnings,
                    "data": data,
                }
            )
            continue
        if existing_matches:
            warnings.append("同一负责人客户池中已有相同联系电话，请确认是否为同一家长的不同学生")
        if phone in seen_phones:
            warnings.append("文件内有其他客户使用相同联系电话，请确认是否为同一家长的不同学生")
        seen.add((phone, name))
        seen_phones.add(phone)
        classified.append(
            {"row_number": row_number, "status": "create", "reason": "可导入", "warnings": warnings, "data": data}
        )
    return classified


def _preview_item(item: dict[str, Any]) -> dict[str, Any]:
    data = item.get("data") or {}
    lead_source = data.get("lead_source")
    return {
        "row_number": item["row_number"],
        "status": item["status"],
        "reason": item["reason"],
        "warnings": item["warnings"],
        "parent_name": data.get("parent_name"),
        "student_name": data.get("student_name"),
        "phone": data.get("phone"),
        "student_grade": data.get("student_grade"),
        "intent_subject": data.get("intent_subject"),
        "current_school": data.get("current_school"),
        "lead_source": lead_source.value if isinstance(lead_source, LeadSource) else lead_source,
        "historical_followup_count": len(item.get("history_entries") or []),
    }


HISTORY_HEADER_PATTERN = re.compile(r"^跟进情况\d*$")
HISTORY_DATE_PATTERN = re.compile(r"(?<!\d)(\d{1,2})\s*(?:[.月/-])\s*(\d{1,2})(?:日)?(?!\d)")


def _history_column_indexes(table: ParsedCustomerTable, mapping: dict[str, str]) -> list[int]:
    start_index = next(
        (index for index, header in enumerate(table.headers) if HISTORY_HEADER_PATTERN.fullmatch(header.strip())),
        None,
    )
    if start_index is None:
        return []
    return [index for index in range(start_index, len(table.headers)) if table.headers[index] not in mapping]


def _extract_history_entries(
    table: ParsedCustomerTable,
    mapping: dict[str, str],
    start_year: int,
) -> dict[int, list[dict[str, Any]]]:
    column_indexes = _history_column_indexes(table, mapping)
    result: dict[int, list[dict[str, Any]]] = {}
    for row_number, row in table.rows:
        current_year = start_year
        previous_month: int | None = None
        entries: list[dict[str, Any]] = []
        for column_index in column_indexes:
            content = _clean_cell(row.get(table.headers[column_index]))
            if not content:
                continue
            matches = list(HISTORY_DATE_PATTERN.finditer(content))
            occurred_at = None
            date_accuracy = "unknown"
            if matches:
                month, day = (int(value) for value in matches[-1].groups())
                if previous_month is not None and previous_month >= 10 and month <= 3:
                    current_year += 1
                try:
                    occurred_at = datetime(current_year, month, day, 12, 0)
                    date_accuracy = "inferred_day"
                    previous_month = month
                except ValueError:
                    occurred_at = None
            entries.append(
                {
                    "source_row": row_number,
                    "source_column": column_index + 1,
                    "sequence": len(entries) + 1,
                    "occurred_at": occurred_at,
                    "date_accuracy": date_accuracy,
                    "content": content,
                }
            )
        result[row_number] = entries
    return result


def _attach_history_entries(
    db: Session,
    classified: list[dict[str, Any]],
    table: ParsedCustomerTable,
    mapping: dict[str, str],
    import_history: bool,
    history_start_year: int,
) -> None:
    by_row = _extract_history_entries(table, mapping, history_start_year) if import_history else {}
    for item in classified:
        can_receive_history = item["status"] == "create" or bool(item.get("existing_customer_id"))
        entries = by_row.get(item["row_number"], []) if can_receive_history else []
        existing_customer_id = item.get("existing_customer_id")
        if existing_customer_id and entries:
            existing = db.scalars(
                select(CustomerImportedFollowup).where(
                    CustomerImportedFollowup.customer_id == existing_customer_id
                )
            ).all()
            existing_keys = {
                (history.content.strip(), history.occurred_at.date() if history.occurred_at else None)
                for history in existing
            }
            entries = [
                entry
                for entry in entries
                if (entry["content"].strip(), entry["occurred_at"].date() if entry["occurred_at"] else None)
                not in existing_keys
            ]
        item["history_entries"] = entries


def build_customer_import_report(
    table: ParsedCustomerTable,
    mapping: dict[str, str],
    classified: list[dict[str, Any]],
) -> dict[str, Any]:
    items = [_preview_item(item) for item in classified[:MAX_PREVIEW_ITEMS]]
    history_entries = [entry for item in classified for entry in item.get("history_entries") or []]
    return {
        "total": len(classified),
        "create_count": sum(item["status"] == "create" for item in classified),
        "skip_count": sum(item["status"] == "skip" for item in classified),
        "invalid_count": sum(item["status"] == "invalid" for item in classified),
        "warning_count": sum(bool(item["warnings"]) for item in classified),
        "historical_followup_count": len(history_entries),
        "undated_historical_followup_count": sum(entry["occurred_at"] is None for entry in history_entries),
        "displayed_count": len(items),
        "headers": table.headers,
        "detected_mapping": mapping,
        "unmapped_headers": [header for header in table.headers if header not in mapping],
        "items": items,
    }


def _mapping_digest(mapping: dict[str, str]) -> str:
    canonical = json.dumps(mapping, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _create_preview_token(
    content: bytes,
    owner_id: UUID,
    mapping: dict[str, str],
    import_history: bool,
    history_start_year: int,
) -> str:
    payload = {
        "file_digest": hashlib.sha256(content).hexdigest(),
        "owner_id": str(owner_id),
        "mapping_digest": _mapping_digest(mapping),
        "import_history": import_history,
        "history_start_year": history_start_year,
        "expires_at": int(time.time()) + PREVIEW_TOKEN_TTL_SECONDS,
    }
    encoded = base64.urlsafe_b64encode(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).decode("ascii").rstrip("=")
    signature = hmac.new(settings.secret_key.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{encoded}.{signature}"


def _verify_preview_token(
    preview_token: str,
    content: bytes,
    owner_id: UUID,
    mapping: dict[str, str],
    import_history: bool,
    history_start_year: int,
) -> None:
    try:
        encoded, supplied_signature = preview_token.split(".", 1)
        expected_signature = hmac.new(
            settings.secret_key.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(supplied_signature, expected_signature):
            raise ValueError
        padded = encoded + "=" * (-len(encoded) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
    except (ValueError, TypeError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError("导入预览凭证无效，请重新预览。") from exc
    if int(payload.get("expires_at", 0)) < int(time.time()):
        raise ValueError("导入预览已过期，请重新预览。")
    if payload.get("file_digest") != hashlib.sha256(content).hexdigest():
        raise ValueError("客户文件已变化，请重新预览。")
    if payload.get("owner_id") != str(owner_id):
        raise ValueError("负责咨询师已变化，请重新预览。")
    if payload.get("mapping_digest") != _mapping_digest(mapping):
        raise ValueError("字段对应已变化，请重新预览。")
    if payload.get("import_history") is not import_history or payload.get("history_start_year") != history_start_year:
        raise ValueError("历史跟进导入设置已变化，请重新预览。")


def preview_customer_import(
    db: Session,
    file_name: str,
    content: bytes,
    owner_id: UUID,
    mapping_override: dict[str, str] | None = None,
    import_history: bool = False,
    history_start_year: int = DEFAULT_HISTORY_START_YEAR,
) -> dict[str, Any]:
    table = parse_customer_import_file(file_name, content)
    mapping = detect_column_mapping(table.headers, mapping_override)
    classified = classify_customer_rows(db, table, mapping, owner_id)
    _attach_history_entries(db, classified, table, mapping, import_history, history_start_year)
    return {
        **build_customer_import_report(table, mapping, classified),
        "preview_token": _create_preview_token(content, owner_id, mapping, import_history, history_start_year),
    }


def apply_customer_import(
    db: Session,
    file_name: str,
    content: bytes,
    owner_id: UUID,
    imported_by: UUID,
    preview_token: str,
    mapping_override: dict[str, str] | None = None,
    import_history: bool = False,
    history_start_year: int = DEFAULT_HISTORY_START_YEAR,
) -> dict[str, Any]:
    table = parse_customer_import_file(file_name, content)
    mapping = detect_column_mapping(table.headers, mapping_override)
    _verify_preview_token(preview_token, content, owner_id, mapping, import_history, history_start_year)
    classified = classify_customer_rows(db, table, mapping, owner_id)
    _attach_history_entries(db, classified, table, mapping, import_history, history_start_year)
    report = {
        **build_customer_import_report(table, mapping, classified),
        "preview_token": preview_token,
    }
    preview_token_digest = hashlib.sha256(preview_token.encode("utf-8")).hexdigest()
    if db.scalar(
        select(CustomerImportBatch.batch_id)
        .where(CustomerImportBatch.preview_token_digest == preview_token_digest)
        .limit(1)
    ):
        raise ValueError("该导入预览已经确认过，请勿重复提交。")
    batch = CustomerImportBatch(
        source_type=Path(file_name).suffix.lower().lstrip("."),
        source_name=Path(file_name).name[:200],
        preview_token_digest=preview_token_digest,
        total_count=report["total"],
        created_count=report["create_count"],
        skipped_count=report["skip_count"],
        invalid_count=report["invalid_count"],
        warning_count=report["warning_count"],
        imported_by=imported_by,
        owner_id=owner_id,
    )
    try:
        db.add(batch)
        db.flush()
        for item in classified:
            customer_id = None
            if item["status"] == "create":
                customer = Customer(owner_id=owner_id, **item["data"])
                db.add(customer)
                db.flush()
                customer_id = customer.customer_id
                record_status = CustomerImportRecordStatus.CREATED
                for history_entry in item.get("history_entries") or []:
                    db.add(
                        CustomerImportedFollowup(
                            batch_id=batch.batch_id,
                            customer_id=customer_id,
                            consultant_id=owner_id,
                            **history_entry,
                        )
                    )
            elif item["status"] == "skip":
                record_status = CustomerImportRecordStatus.SKIPPED
                customer_id = item.get("existing_customer_id")
                if customer_id:
                    for history_entry in item.get("history_entries") or []:
                        db.add(
                            CustomerImportedFollowup(
                                batch_id=batch.batch_id,
                                customer_id=customer_id,
                                consultant_id=owner_id,
                                **history_entry,
                            )
                        )
            else:
                record_status = CustomerImportRecordStatus.INVALID
            db.add(
                CustomerImportRecord(
                    batch_id=batch.batch_id,
                    row_number=item["row_number"],
                    status=record_status,
                    customer_id=customer_id,
                    reason=item["reason"],
                    warnings=item["warnings"],
                )
            )
        add_audit_log(
            db,
            action="customer.import",
            entity_type="customer_import_batch",
            entity_id=batch.batch_id,
            actor_id=imported_by,
            summary="确认导入客户文件",
            details={
                "total_count": batch.total_count,
                "created_count": batch.created_count,
                "skipped_count": batch.skipped_count,
                "invalid_count": batch.invalid_count,
                "owner_id": str(owner_id),
                "historical_followup_count": report["historical_followup_count"],
            },
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ValueError("该导入预览已经确认过，请勿重复提交。") from exc
    except Exception:
        db.rollback()
        raise
    return {**report, "batch_id": batch.batch_id}


def _customer_has_activity(db: Session, customer: Customer) -> bool:
    if customer.current_stage != CustomerStage.NEW_LEAD:
        return True
    return any(
        db.scalar(select(model.customer_id).where(model.customer_id == customer.customer_id).limit(1)) is not None
        for model in ACTIVITY_MODELS
    )


def revert_customer_import_batch(
    db: Session,
    batch: CustomerImportBatch,
    reverted_by: UUID,
) -> dict[str, Any]:
    records = list(
        db.scalars(
            select(CustomerImportRecord).where(
                CustomerImportRecord.batch_id == batch.batch_id,
                CustomerImportRecord.status.in_(
                    [CustomerImportRecordStatus.CREATED, CustomerImportRecordStatus.RETAINED]
                ),
            )
        ).all()
    )
    reverted = 0
    retained_ids: list[UUID] = []
    for record in records:
        customer = db.get(Customer, record.customer_id) if record.customer_id else None
        if not customer or customer.is_deleted:
            record.status = CustomerImportRecordStatus.REVERTED
            record.reason = "客户已经撤回或不存在"
            db.add(record)
            continue
        if _customer_has_activity(db, customer):
            record.status = CustomerImportRecordStatus.RETAINED
            record.reason = "客户已产生跟进、邀约、任务、阶段变化或结果，未自动撤回"
            retained_ids.append(customer.customer_id)
            db.add(record)
            continue
        customer.is_deleted = True
        record.status = CustomerImportRecordStatus.REVERTED
        record.reason = "已安全撤回，客户历史记录保留为软删除状态"
        db.add(customer)
        db.add(record)
        reverted += 1

    db.flush()
    batch.reverted_count = sum(
        record.status == CustomerImportRecordStatus.REVERTED
        for record in db.scalars(
            select(CustomerImportRecord).where(CustomerImportRecord.batch_id == batch.batch_id)
        ).all()
    )
    batch.retained_count = len(retained_ids)
    batch.status = (
        CustomerImportBatchStatus.PARTIALLY_REVERTED
        if retained_ids
        else CustomerImportBatchStatus.REVERTED
    )
    batch.reverted_by = reverted_by
    db.add(batch)
    add_audit_log(
        db,
        action="customer.revert_import_batch",
        entity_type="customer_import_batch",
        entity_id=batch.batch_id,
        actor_id=reverted_by,
        summary="撤回客户导入批次",
        details={"reverted_count": reverted, "retained_count": len(retained_ids)},
    )
    db.commit()
    return {
        "batch_id": batch.batch_id,
        "status": batch.status,
        "reverted": reverted,
        "retained": len(retained_ids),
        "retained_customer_ids": retained_ids,
    }

from collections.abc import Callable
from dataclasses import dataclass
from difflib import SequenceMatcher
import re
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.knowledge import KnowledgeImportBatch, KnowledgeItem, KnowledgeItemType, KnowledgeReviewStatus


ValidationRule = Callable[[dict[str, Any]], str | None]
ImportStatus = Literal["create", "skip", "invalid"]

CONTENT_FIELDS = (
    "title",
    "parent_expression",
    "real_reason",
    "wrong_way",
    "content",
    "strategy",
    "script",
    "next_action",
    "talking_points",
    "diagnostic_questions",
    "recommended_action",
)
COMPLIANCE_PHRASES = {
    "保过": "含有结果保证用语“保过”",
    "保证录取": "含有结果保证用语“保证录取”",
    "保证提分": "含有结果保证用语“保证提分”",
    "百分百提分": "含有绝对化承诺“百分百提分”",
    "包上重点": "含有结果保证用语“包上重点”",
    "内部关系": "含有不当承诺“内部关系”",
    "押中原题": "含有不当承诺“押中原题”",
}
PROMOTION_PHRASES = {
    "限时优惠": "含有促销用语“限时优惠”",
    "最后名额": "含有稀缺营销用语“最后名额”",
    "今天报名": "含有催促成交用语“今天报名”",
    "立即抢购": "含有促销用语“立即抢购”",
}


@dataclass(frozen=True)
class ClassifiedPayload:
    payload: dict[str, Any]
    status: ImportStatus
    reason: str
    warnings: tuple[str, ...] = ()


def _normalized_title(value: str | None) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", (value or "").lower())


def _is_similar_title(left: str, right: str) -> bool:
    if min(len(left), len(right)) < 4:
        return False
    ratio = SequenceMatcher(None, left, right).ratio()
    contains_most_text = (
        min(len(left), len(right)) >= 6
        and min(len(left), len(right)) / max(len(left), len(right)) >= 0.7
    )
    return ratio >= 0.78 or (contains_most_text and (left in right or right in left))


def _compliance_warnings(payload: dict[str, Any]) -> list[str]:
    text = "\n".join(str(payload.get(field) or "") for field in CONTENT_FIELDS)
    warnings = [message for phrase, message in COMPLIANCE_PHRASES.items() if phrase in text]
    warnings.extend(message for phrase, message in PROMOTION_PHRASES.items() if phrase in text)
    if payload.get("_source_missing") or not payload.get("source_file"):
        warnings.append("未记录资料来源，发布前需要补充来源")
    return warnings[:4]


def classify_import_payloads(
    db: Session,
    payloads: list[dict[str, Any]],
    validate: ValidationRule | None = None,
) -> list[ClassifiedPayload]:
    existing_items = db.scalars(
        select(KnowledgeItem).where(KnowledgeItem.is_deleted.is_(False))
    ).all()
    existing_keys = {(item.item_type, item.title) for item in existing_items}
    similarity_candidates = [
        (item.item_type, item.title, _normalized_title(item.title))
        for item in existing_items
        if _normalized_title(item.title)
    ]
    classified: list[ClassifiedPayload] = []
    seen_keys: set[tuple[KnowledgeItemType | None, str | None]] = set()
    for payload in payloads:
        validation_reason = validate(payload) if validate else None
        duplicate_key = (payload.get("item_type"), payload.get("title"))
        if validation_reason:
            status, reason = "invalid", validation_reason
            warnings: list[str] = []
        elif duplicate_key in existing_keys:
            status, reason = "skip", "同标题、同类型已存在"
            warnings = []
        elif duplicate_key in seen_keys:
            status, reason = "skip", "导入资料内存在同标题、同类型重复条目"
            warnings = []
        else:
            warnings = _compliance_warnings(payload)
            normalized_title = _normalized_title(payload.get("title"))
            similar_title = next(
                (
                    title
                    for item_type, title, candidate in similarity_candidates
                    if item_type == payload.get("item_type")
                    and title != payload.get("title")
                    and _is_similar_title(normalized_title, candidate)
                ),
                None,
            )
            if similar_title:
                warnings.insert(0, f"疑似与“{similar_title}”内容相似，请审核是否需要合并")
            warnings = warnings[:4]
            status = "create"
            reason = (
                f"校验通过，有 {len(warnings)} 项提示，需审核确认"
                if warnings
                else "校验通过，可进入待审核区"
            )
            seen_keys.add(duplicate_key)
            if normalized_title:
                similarity_candidates.append(
                    (payload.get("item_type"), payload.get("title"), normalized_title)
                )
        classified.append(ClassifiedPayload(payload, status, reason, tuple(warnings)))
    return classified


def build_import_preview(classified: list[ClassifiedPayload]) -> dict[str, Any]:
    items = []
    counts = {"create": 0, "skip": 0, "invalid": 0}
    warning_count = 0
    for index, item in enumerate(classified, start=2):
        payload = item.payload
        counts[item.status] += 1
        if item.warnings:
            warning_count += 1
        items.append(
            {
                "title": payload.get("title") or f"第 {index} 行未填写标题",
                "item_type": payload.get("item_type"),
                "category": payload.get("category") or "未分类",
                "source_file": payload.get("source_file"),
                "priority": payload.get("priority") or "P1",
                "status": item.status,
                "reason": item.reason,
                "warnings": list(item.warnings),
            }
        )
    return {
        "total": len(classified),
        "create_count": counts["create"],
        "skip_count": counts["skip"],
        "invalid_count": counts["invalid"],
        "warning_count": warning_count,
        "items": items,
    }


def apply_pending_import(
    db: Session,
    classified: list[ClassifiedPayload],
    imported_by: UUID,
    source_type: str,
    source_name: str,
) -> dict[str, Any]:
    creatable = [item for item in classified if item.status == "create"]
    skipped = len(classified) - len(creatable)
    if not creatable:
        return {"batch_id": None, "created": 0, "skipped": skipped, "total": len(classified)}

    batch = KnowledgeImportBatch(
        source_type=source_type,
        source_name=source_name,
        total_count=len(classified),
        created_count=len(creatable),
        skipped_count=skipped,
        imported_by=imported_by,
    )
    db.add(batch)
    db.flush()
    for item in creatable:
        payload = {
            key: value
            for key, value in item.payload.items()
            if not key.startswith("_")
        }
        if item.warnings:
            payload["review_notes"] = "导入提示：" + "；".join(item.warnings)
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
        "created": len(creatable),
        "skipped": skipped,
        "total": len(classified),
    }

from collections.abc import Callable
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.knowledge import KnowledgeImportBatch, KnowledgeItem, KnowledgeItemType, KnowledgeReviewStatus


ValidationRule = Callable[[dict[str, Any]], str | None]
ClassifiedPayload = tuple[dict[str, Any], str, str]


def find_existing_item(db: Session, payload: dict[str, Any]) -> KnowledgeItem | None:
    title = payload.get("title")
    item_type = payload.get("item_type")
    if not title or not item_type:
        return None
    return db.scalar(
        select(KnowledgeItem).where(
            KnowledgeItem.title == title,
            KnowledgeItem.item_type == item_type,
            KnowledgeItem.is_deleted.is_(False),
        )
    )


def classify_import_payloads(
    db: Session,
    payloads: list[dict[str, Any]],
    validate: ValidationRule | None = None,
) -> list[ClassifiedPayload]:
    classified: list[ClassifiedPayload] = []
    seen_keys: set[tuple[KnowledgeItemType | None, str | None]] = set()
    for payload in payloads:
        validation_reason = validate(payload) if validate else None
        duplicate_key = (payload.get("item_type"), payload.get("title"))
        if validation_reason:
            status, reason = "invalid", validation_reason
        elif find_existing_item(db, payload):
            status, reason = "skip", "同标题、同类型已存在"
        elif duplicate_key in seen_keys:
            status, reason = "skip", "导入资料内存在同标题、同类型重复条目"
        else:
            status, reason = "create", "校验通过，可进入待审核区"
            seen_keys.add(duplicate_key)
        classified.append((payload, status, reason))
    return classified


def build_import_preview(classified: list[ClassifiedPayload]) -> dict[str, Any]:
    items = []
    counts = {"create": 0, "skip": 0, "invalid": 0}
    for index, (payload, status, reason) in enumerate(classified, start=2):
        counts[status] += 1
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
        "total": len(classified),
        "create_count": counts["create"],
        "skip_count": counts["skip"],
        "invalid_count": counts["invalid"],
        "items": items,
    }


def apply_pending_import(
    db: Session,
    classified: list[ClassifiedPayload],
    imported_by: UUID,
    source_type: str,
    source_name: str,
) -> dict[str, Any]:
    creatable = [payload for payload, status, _ in classified if status == "create"]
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
    for payload in creatable:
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

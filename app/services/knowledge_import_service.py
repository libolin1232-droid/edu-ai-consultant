from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from uuid import UUID

from app.models.knowledge import KnowledgeImportBatch, KnowledgeItem, KnowledgeReviewStatus
from app.scripts.seed_knowledge_data import load_seed_items


def _existing_item(db: Session, payload: dict[str, Any]) -> KnowledgeItem | None:
    return db.scalar(
        select(KnowledgeItem).where(
            KnowledgeItem.title == payload["title"],
            KnowledgeItem.item_type == payload["item_type"],
            KnowledgeItem.is_deleted.is_(False),
        )
    )


def preview_seed_import(db: Session) -> dict[str, Any]:
    preview_items = []
    create_count = 0
    skip_count = 0
    for payload in load_seed_items():
        existing = _existing_item(db, payload)
        if existing:
            status = "skip"
            reason = "同标题、同类型已存在"
            skip_count += 1
        else:
            status = "create"
            reason = "可新增"
            create_count += 1
        preview_items.append(
            {
                "title": payload["title"],
                "item_type": payload["item_type"],
                "category": payload.get("category") or "未分类",
                "source_file": payload.get("source_file"),
                "priority": payload.get("priority") or "P1",
                "status": status,
                "reason": reason,
            }
        )
    return {
        "total": len(preview_items),
        "create_count": create_count,
        "skip_count": skip_count,
        "items": preview_items,
    }


def apply_seed_import(db: Session, imported_by: UUID) -> dict[str, int | UUID | None]:
    payloads = load_seed_items()
    new_payloads = [payload for payload in payloads if not _existing_item(db, payload)]
    if not new_payloads:
        return {"batch_id": None, "created": 0, "skipped": len(payloads), "total": len(payloads)}

    batch = KnowledgeImportBatch(
        source_type="seed_markdown",
        source_name="内置 Markdown 种子资料",
        total_count=len(payloads),
        created_count=len(new_payloads),
        skipped_count=len(payloads) - len(new_payloads),
        imported_by=imported_by,
    )
    db.add(batch)
    db.flush()
    created = 0
    skipped = 0
    for payload in payloads:
        if _existing_item(db, payload):
            skipped += 1
            continue
        db.add(
            KnowledgeItem(
                **payload,
                review_status=KnowledgeReviewStatus.PENDING_REVIEW,
                import_batch_id=batch.batch_id,
                is_active=False,
            )
        )
        created += 1
    db.commit()
    return {
        "batch_id": batch.batch_id,
        "created": created,
        "skipped": skipped,
        "total": created + skipped,
    }

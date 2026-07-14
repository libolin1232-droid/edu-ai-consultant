from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.knowledge import KnowledgeItem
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


def apply_seed_import(db: Session) -> dict[str, int]:
    created = 0
    skipped = 0
    for payload in load_seed_items():
        if _existing_item(db, payload):
            skipped += 1
            continue
        db.add(KnowledgeItem(**payload))
        created += 1
    db.commit()
    return {
        "created": created,
        "skipped": skipped,
        "total": created + skipped,
    }

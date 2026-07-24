from datetime import datetime
from enum import Enum
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.knowledge import (
    KnowledgeItem,
    KnowledgeItemType,
    KnowledgeItemVersion,
    KnowledgeReviewStatus,
)
from app.services.system_service import add_audit_log


SNAPSHOT_FIELDS = (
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
    "review_status",
    "import_batch_id",
    "review_notes",
    "reviewed_by",
    "reviewed_at",
    "published_by",
    "published_at",
    "is_active",
    "is_deleted",
    "created_at",
    "updated_at",
)

RESTORABLE_FIELDS = (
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
)


def _json_value(value: object) -> object:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def knowledge_snapshot(item: KnowledgeItem) -> dict[str, object]:
    return {field: _json_value(getattr(item, field)) for field in SNAPSHOT_FIELDS}


def record_knowledge_version(
    db: Session,
    *,
    item: KnowledgeItem,
    change_type: str,
    changed_by: UUID,
    change_notes: str | None = None,
) -> KnowledgeItemVersion:
    last_version = db.scalar(
        select(func.max(KnowledgeItemVersion.version_number)).where(
            KnowledgeItemVersion.knowledge_id == item.knowledge_id
        )
    )
    version = KnowledgeItemVersion(
        knowledge_id=item.knowledge_id,
        version_number=int(last_version or 0) + 1,
        change_type=change_type,
        changed_by=changed_by,
        snapshot=knowledge_snapshot(item),
        change_notes=(change_notes or "").strip() or None,
    )
    db.add(version)
    db.flush()
    return version


def ensure_knowledge_baseline(
    db: Session,
    *,
    item: KnowledgeItem,
    changed_by: UUID,
) -> KnowledgeItemVersion | None:
    exists = db.scalar(
        select(KnowledgeItemVersion.version_id)
        .where(KnowledgeItemVersion.knowledge_id == item.knowledge_id)
        .limit(1)
    )
    if exists:
        return None
    return record_knowledge_version(
        db,
        item=item,
        change_type="baseline",
        changed_by=changed_by,
        change_notes="首次启用版本历史时保留的当前内容。",
    )


def list_knowledge_versions(
    db: Session,
    *,
    knowledge_id: UUID,
    limit: int = 100,
) -> list[KnowledgeItemVersion]:
    return list(
        db.scalars(
            select(KnowledgeItemVersion)
            .where(KnowledgeItemVersion.knowledge_id == knowledge_id)
            .order_by(KnowledgeItemVersion.version_number.desc())
            .limit(limit)
        ).all()
    )


def restore_knowledge_version(
    db: Session,
    *,
    item: KnowledgeItem,
    version_number: int,
    restored_by: UUID,
    reason: str,
) -> tuple[KnowledgeItem, KnowledgeItemVersion]:
    target = db.scalar(
        select(KnowledgeItemVersion).where(
            KnowledgeItemVersion.knowledge_id == item.knowledge_id,
            KnowledgeItemVersion.version_number == version_number,
        )
    )
    if not target:
        raise LookupError("Knowledge version not found.")

    ensure_knowledge_baseline(db, item=item, changed_by=restored_by)
    for field in RESTORABLE_FIELDS:
        value = target.snapshot.get(field)
        if field == "item_type":
            value = KnowledgeItemType(value)
        elif field == "tags":
            value = list(value or [])
        setattr(item, field, value)

    item.review_status = KnowledgeReviewStatus.PENDING_REVIEW
    item.is_active = False
    item.review_notes = None
    item.reviewed_by = None
    item.reviewed_at = None
    item.published_by = None
    item.published_at = None
    db.add(item)
    restored_version = record_knowledge_version(
        db,
        item=item,
        change_type="restored",
        changed_by=restored_by,
        change_notes=reason,
    )
    add_audit_log(
        db,
        action="knowledge.restore_version",
        entity_type="knowledge_item",
        entity_id=item.knowledge_id,
        actor_id=restored_by,
        summary="恢复知识条目历史版本",
        details={
            "restored_from_version": version_number,
            "new_version_number": restored_version.version_number,
        },
    )
    db.commit()
    db.refresh(item)
    db.refresh(restored_version)
    return item, restored_version

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.knowledge import (
    KnowledgeImportBatch,
    KnowledgeImportBatchStatus,
    KnowledgeItem,
    KnowledgeReviewStatus,
)
from app.services.knowledge_version_service import (
    ensure_knowledge_baseline,
    record_knowledge_version,
)
from app.services.system_service import add_audit_log


REVIEWABLE_STATUSES = {
    KnowledgeReviewStatus.PENDING_REVIEW,
    KnowledgeReviewStatus.CHANGES_REQUESTED,
    KnowledgeReviewStatus.REJECTED,
}


def get_review_queue(
    db: Session,
    review_status: KnowledgeReviewStatus | None = None,
    batch_id: UUID | None = None,
    limit: int = 300,
) -> dict:
    base = select(KnowledgeItem).where(KnowledgeItem.is_deleted.is_(False))
    if review_status:
        base = base.where(KnowledgeItem.review_status == review_status)
    else:
        base = base.where(
            KnowledgeItem.review_status.in_(
                [
                    KnowledgeReviewStatus.PENDING_REVIEW,
                    KnowledgeReviewStatus.CHANGES_REQUESTED,
                    KnowledgeReviewStatus.APPROVED,
                    KnowledgeReviewStatus.REJECTED,
                ]
            )
        )
    if batch_id:
        base = base.where(KnowledgeItem.import_batch_id == batch_id)
    items = list(db.scalars(base.order_by(KnowledgeItem.created_at.asc()).limit(limit)).all())

    count_rows = db.execute(
        select(KnowledgeItem.review_status, func.count(KnowledgeItem.knowledge_id))
        .where(KnowledgeItem.is_deleted.is_(False))
        .group_by(KnowledgeItem.review_status)
    ).all()
    counts = {status.value: count for status, count in count_rows}
    return {
        "summary": {
            "pending_review": counts.get(KnowledgeReviewStatus.PENDING_REVIEW.value, 0),
            "changes_requested": counts.get(KnowledgeReviewStatus.CHANGES_REQUESTED.value, 0),
            "approved": counts.get(KnowledgeReviewStatus.APPROVED.value, 0),
            "published": counts.get(KnowledgeReviewStatus.PUBLISHED.value, 0),
            "rejected": counts.get(KnowledgeReviewStatus.REJECTED.value, 0),
        },
        "items": items,
    }


def review_item(
    db: Session,
    item: KnowledgeItem,
    decision: str,
    notes: str | None,
    reviewed_by: UUID,
) -> KnowledgeItem:
    if item.review_status in {KnowledgeReviewStatus.PUBLISHED, KnowledgeReviewStatus.ARCHIVED}:
        raise ValueError("Published or archived knowledge cannot be reviewed again without editing it first.")
    target_map = {
        "approve": KnowledgeReviewStatus.APPROVED,
        "request_changes": KnowledgeReviewStatus.CHANGES_REQUESTED,
        "reject": KnowledgeReviewStatus.REJECTED,
    }
    target = target_map.get(decision)
    if not target:
        raise ValueError("Unsupported review decision.")
    if decision in {"request_changes", "reject"} and not (notes or "").strip():
        raise ValueError("Review notes are required for changes or rejection.")
    ensure_knowledge_baseline(db, item=item, changed_by=reviewed_by)
    item.review_status = target
    item.review_notes = (notes or "").strip() or None
    item.reviewed_by = reviewed_by
    item.reviewed_at = datetime.now(timezone.utc)
    item.is_active = False
    db.add(item)
    version = record_knowledge_version(
        db,
        item=item,
        change_type=f"review_{decision}",
        changed_by=reviewed_by,
        change_notes=notes,
    )
    add_audit_log(
        db,
        action="knowledge.review",
        entity_type="knowledge_item",
        entity_id=item.knowledge_id,
        actor_id=reviewed_by,
        summary="审核知识条目",
        details={
            "decision": decision,
            "target_status": target.value,
            "new_version_number": version.version_number,
        },
    )
    db.commit()
    db.refresh(item)
    return item


def _refresh_batch_status(db: Session, batch_id: UUID, published_by: UUID | None = None) -> None:
    batch = db.get(KnowledgeImportBatch, batch_id)
    if not batch or batch.status == KnowledgeImportBatchStatus.REVERTED:
        return
    statuses = list(
        db.scalars(
            select(KnowledgeItem.review_status).where(
                KnowledgeItem.import_batch_id == batch_id,
                KnowledgeItem.is_deleted.is_(False),
            )
        ).all()
    )
    published = sum(status == KnowledgeReviewStatus.PUBLISHED for status in statuses)
    if statuses and published == len(statuses):
        batch.status = KnowledgeImportBatchStatus.PUBLISHED
        batch.published_by = published_by
        batch.published_at = datetime.now(timezone.utc)
    elif published:
        batch.status = KnowledgeImportBatchStatus.PARTIALLY_PUBLISHED
    else:
        batch.status = KnowledgeImportBatchStatus.PENDING_REVIEW
    db.add(batch)


def publish_items(
    db: Session,
    published_by: UUID,
    knowledge_ids: list[UUID],
    batch_id: UUID | None = None,
) -> dict[str, int]:
    stmt = select(KnowledgeItem).where(KnowledgeItem.is_deleted.is_(False))
    if batch_id:
        stmt = stmt.where(KnowledgeItem.import_batch_id == batch_id)
    if knowledge_ids:
        stmt = stmt.where(KnowledgeItem.knowledge_id.in_(knowledge_ids))
    items = list(db.scalars(stmt).all())
    published = 0
    affected_batches: set[UUID] = set()
    now = datetime.now(timezone.utc)
    for item in items:
        if item.review_status != KnowledgeReviewStatus.APPROVED:
            continue
        ensure_knowledge_baseline(db, item=item, changed_by=published_by)
        item.review_status = KnowledgeReviewStatus.PUBLISHED
        item.is_active = True
        item.published_by = published_by
        item.published_at = now
        db.add(item)
        record_knowledge_version(
            db,
            item=item,
            change_type="published",
            changed_by=published_by,
        )
        published += 1
        if item.import_batch_id:
            affected_batches.add(item.import_batch_id)
    db.flush()
    for affected_batch_id in affected_batches:
        _refresh_batch_status(db, affected_batch_id, published_by)
    add_audit_log(
        db,
        action="knowledge.publish",
        entity_type="knowledge_batch" if batch_id else "knowledge_item_set",
        entity_id=batch_id,
        actor_id=published_by,
        summary="发布审核通过的知识",
        details={
            "published_count": published,
            "skipped_count": len(items) - published,
            "selected_count": len(knowledge_ids),
        },
    )
    db.commit()
    return {"published": published, "skipped": len(items) - published}


def list_import_batches(db: Session, limit: int = 100) -> list[KnowledgeImportBatch]:
    return list(
        db.scalars(
            select(KnowledgeImportBatch)
            .order_by(KnowledgeImportBatch.created_at.desc())
            .limit(limit)
        ).all()
    )


def revert_import_batch(db: Session, batch: KnowledgeImportBatch, reverted_by: UUID) -> dict:
    items = list(
        db.scalars(
            select(KnowledgeItem).where(
                KnowledgeItem.import_batch_id == batch.batch_id,
                KnowledgeItem.is_deleted.is_(False),
            )
        ).all()
    )
    for item in items:
        ensure_knowledge_baseline(db, item=item, changed_by=reverted_by)
        item.review_status = KnowledgeReviewStatus.ARCHIVED
        item.is_active = False
        db.add(item)
        record_knowledge_version(
            db,
            item=item,
            change_type="archived",
            changed_by=reverted_by,
            change_notes="导入批次撤回。",
        )
    batch.status = KnowledgeImportBatchStatus.REVERTED
    batch.reverted_by = reverted_by
    batch.reverted_at = datetime.now(timezone.utc)
    db.add(batch)
    add_audit_log(
        db,
        action="knowledge.revert_batch",
        entity_type="knowledge_batch",
        entity_id=batch.batch_id,
        actor_id=reverted_by,
        summary="撤回知识导入批次",
        details={"archived_count": len(items)},
    )
    db.commit()
    return {"batch_id": batch.batch_id, "archived": len(items), "status": batch.status}

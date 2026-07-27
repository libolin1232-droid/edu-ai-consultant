from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db.workspace_scope import get_session_workspace
from app.models.customer import Customer
from app.models.conversion import ConversionOutcomeStatus, CustomerConversionOutcome
from app.models.followup import CustomerFollowup, PrimaryObjection
from app.models.knowledge import KnowledgeItem, KnowledgeItemType, KnowledgeReviewStatus
from app.models.knowledge_usage import KnowledgeUsageEvent, KnowledgeUsageEventType
from app.models.user import UserRole
from app.schemas.knowledge import KnowledgeItemCreate, KnowledgeItemUpdate, KnowledgeUsageEventCreate
from app.services.knowledge_version_service import (
    ensure_knowledge_baseline,
    record_knowledge_version,
)
from app.services.system_service import add_audit_log
from app.services.workspace_service import list_active_workspace_users


def create_knowledge_item(
    db: Session,
    payload: KnowledgeItemCreate,
    *,
    created_by: UUID,
) -> KnowledgeItem:
    values = payload.model_dump()
    values["is_active"] = False
    item = KnowledgeItem(**values, review_status=KnowledgeReviewStatus.PENDING_REVIEW)
    db.add(item)
    db.flush()
    record_knowledge_version(
        db,
        item=item,
        change_type="created",
        changed_by=created_by,
    )
    add_audit_log(
        db,
        action="knowledge.create",
        entity_type="knowledge_item",
        entity_id=item.knowledge_id,
        actor_id=created_by,
        summary="新建知识条目",
        details={"review_status": item.review_status.value},
    )
    db.commit()
    db.refresh(item)
    return item


def update_knowledge_item(
    db: Session,
    item: KnowledgeItem,
    payload: KnowledgeItemUpdate,
    *,
    updated_by: UUID,
) -> KnowledgeItem:
    values = payload.model_dump(exclude_unset=True)
    if not values:
        return item
    ensure_knowledge_baseline(db, item=item, changed_by=updated_by)
    if values.get("is_active") is True and item.review_status != KnowledgeReviewStatus.PUBLISHED:
        values["is_active"] = False
    substantive_fields = set(values) - {"is_active"}
    for field, value in values.items():
        setattr(item, field, value)
    if substantive_fields:
        item.review_status = KnowledgeReviewStatus.PENDING_REVIEW
        item.is_active = False
        item.review_notes = None
        item.reviewed_by = None
        item.reviewed_at = None
    db.add(item)
    change_type = "edited" if substantive_fields else "activation_changed"
    version = record_knowledge_version(
        db,
        item=item,
        change_type=change_type,
        changed_by=updated_by,
    )
    add_audit_log(
        db,
        action="knowledge.update",
        entity_type="knowledge_item",
        entity_id=item.knowledge_id,
        actor_id=updated_by,
        summary="更新知识条目",
        details={
            "changed_fields": sorted(values),
            "new_version_number": version.version_number,
            "review_status": item.review_status.value,
        },
    )
    db.commit()
    db.refresh(item)
    return item


def soft_delete_knowledge_item(
    db: Session,
    item: KnowledgeItem,
    *,
    deleted_by: UUID,
) -> None:
    ensure_knowledge_baseline(db, item=item, changed_by=deleted_by)
    item.is_deleted = True
    item.is_active = False
    db.add(item)
    version = record_knowledge_version(
        db,
        item=item,
        change_type="deleted",
        changed_by=deleted_by,
    )
    add_audit_log(
        db,
        action="knowledge.delete",
        entity_type="knowledge_item",
        entity_id=item.knowledge_id,
        actor_id=deleted_by,
        summary="停用并删除知识条目",
        details={"new_version_number": version.version_number},
    )
    db.commit()


def create_knowledge_usage_event(
    db: Session,
    knowledge_id: UUID,
    recorded_by: UUID,
    payload: KnowledgeUsageEventCreate,
) -> KnowledgeUsageEvent:
    if payload.event_type == KnowledgeUsageEventType.ADOPTED and payload.customer_id:
        existing = db.scalar(
            select(KnowledgeUsageEvent).where(
                KnowledgeUsageEvent.knowledge_id == knowledge_id,
                KnowledgeUsageEvent.recorded_by == recorded_by,
                KnowledgeUsageEvent.customer_id == payload.customer_id,
                KnowledgeUsageEvent.event_type == KnowledgeUsageEventType.ADOPTED,
            ).limit(1)
        )
        if existing:
            return existing
    event = KnowledgeUsageEvent(
        knowledge_id=knowledge_id,
        recorded_by=recorded_by,
        **payload.model_dump(),
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    return event


def summarize_knowledge_usage(db: Session) -> list[dict[str, object]]:
    rows = db.execute(
        select(
            KnowledgeUsageEvent.knowledge_id,
            KnowledgeUsageEvent.event_type,
            func.count(KnowledgeUsageEvent.event_id),
        ).group_by(KnowledgeUsageEvent.knowledge_id, KnowledgeUsageEvent.event_type)
    ).all()
    summaries: dict[UUID, dict[str, object]] = {}
    for knowledge_id, event_type, count in rows:
        item = summaries.setdefault(
            knowledge_id,
            {"knowledge_id": knowledge_id, "copied_count": 0, "adopted_count": 0},
        )
        if event_type == KnowledgeUsageEventType.COPIED:
            item["copied_count"] = int(count)
        elif event_type == KnowledgeUsageEventType.ADOPTED:
            item["adopted_count"] = int(count)
    return list(summaries.values())


def analyze_knowledge_effectiveness(
    db: Session,
    recorded_by: UUID | None = None,
    start_at: datetime | None = None,
    end_at: datetime | None = None,
    period_key: str = "all",
    min_sample_size: int = 3,
) -> dict[str, object]:
    report_end_at = end_at or datetime.now(timezone.utc)
    event_stmt = select(KnowledgeUsageEvent)
    if recorded_by:
        event_stmt = event_stmt.where(KnowledgeUsageEvent.recorded_by == recorded_by)
    if start_at:
        event_stmt = event_stmt.where(KnowledgeUsageEvent.created_at >= start_at)
    event_stmt = event_stmt.where(KnowledgeUsageEvent.created_at <= report_end_at)
    events = list(db.scalars(event_stmt).all())

    knowledge_ids = {event.knowledge_id for event in events}
    knowledge_map = {
        item.knowledge_id: item
        for item in db.scalars(select(KnowledgeItem).where(KnowledgeItem.knowledge_id.in_(knowledge_ids))).all()
    } if knowledge_ids else {}

    adopted_customer_ids = {
        event.customer_id
        for event in events
        if event.event_type == KnowledgeUsageEventType.ADOPTED and event.customer_id
    }
    outcome_map = {
        outcome.customer_id: outcome
        for outcome in db.scalars(
            select(CustomerConversionOutcome).where(CustomerConversionOutcome.customer_id.in_(adopted_customer_ids))
        ).all()
    } if adopted_customer_ids else {}

    grouped: dict[UUID, list[KnowledgeUsageEvent]] = {}
    for event in events:
        grouped.setdefault(event.knowledge_id, []).append(event)

    items: list[dict[str, object]] = []
    for knowledge_id, item_events in grouped.items():
        knowledge = knowledge_map.get(knowledge_id)
        if not knowledge:
            continue
        usage_customers = {event.customer_id for event in item_events if event.customer_id}
        adopted_customers = {
            event.customer_id
            for event in item_events
            if event.event_type == KnowledgeUsageEventType.ADOPTED and event.customer_id
        }
        outcomes = [outcome_map[customer_id] for customer_id in adopted_customers if customer_id in outcome_map]
        won = [outcome for outcome in outcomes if outcome.status == ConversionOutcomeStatus.WON]
        lost = [outcome for outcome in outcomes if outcome.status == ConversionOutcomeStatus.LOST]
        paused = [outcome for outcome in outcomes if outcome.status == ConversionOutcomeStatus.PAUSED]
        attributed_amount = round(sum(float(outcome.deal_amount or 0) for outcome in won), 2)
        sample_sufficient = len(outcomes) >= min_sample_size
        won_rate = round(len(won) / len(outcomes), 4) if outcomes else 0
        if not sample_sufficient:
            performance_label = "observe_more"
        elif won_rate >= 0.6:
            performance_label = "high_value"
        elif len(adopted_customers) >= min_sample_size and won_rate < 0.3:
            performance_label = "high_adoption_low_conversion"
        else:
            performance_label = "normal"
        items.append(
            {
                "knowledge_id": knowledge_id,
                "title": knowledge.title,
                "item_type": knowledge.item_type,
                "category": knowledge.category,
                "is_active": knowledge.is_active,
                "copied_count": sum(event.event_type == KnowledgeUsageEventType.COPIED for event in item_events),
                "adopted_count": sum(event.event_type == KnowledgeUsageEventType.ADOPTED for event in item_events),
                "usage_customer_count": len(usage_customers),
                "adopted_customer_count": len(adopted_customers),
                "outcome_customer_count": len(outcomes),
                "won_customer_count": len(won),
                "lost_customer_count": len(lost),
                "paused_customer_count": len(paused),
                "won_rate": won_rate,
                "attributed_deal_amount": attributed_amount,
                "sample_sufficient": sample_sufficient,
                "performance_label": performance_label,
            }
        )
    items.sort(
        key=lambda item: (
            -int(item["won_customer_count"]),
            -int(item["adopted_count"]),
            -int(item["copied_count"]),
            str(item["title"]),
        )
    )

    all_outcomes = list(outcome_map.values())
    won_outcomes = [outcome for outcome in all_outcomes if outcome.status == ConversionOutcomeStatus.WON]
    return {
        "period_key": period_key,
        "start_at": start_at,
        "end_at": report_end_at,
        "min_sample_size": min_sample_size,
        "total_events": len(events),
        "copied_events": sum(event.event_type == KnowledgeUsageEventType.COPIED for event in events),
        "adopted_events": sum(event.event_type == KnowledgeUsageEventType.ADOPTED for event in events),
        "used_knowledge_count": len(grouped),
        "usage_customer_count": len({event.customer_id for event in events if event.customer_id}),
        "outcome_customer_count": len(all_outcomes),
        "won_customer_count": len(won_outcomes),
        "lost_customer_count": sum(outcome.status == ConversionOutcomeStatus.LOST for outcome in all_outcomes),
        "paused_customer_count": sum(outcome.status == ConversionOutcomeStatus.PAUSED for outcome in all_outcomes),
        "attributed_deal_amount": round(sum(float(outcome.deal_amount or 0) for outcome in won_outcomes), 2),
        "insufficient_sample_item_count": sum(not bool(item["sample_sufficient"]) for item in items),
        "high_value_item_count": sum(item["performance_label"] == "high_value" for item in items),
        "low_conversion_item_count": sum(
            item["performance_label"] == "high_adoption_low_conversion" for item in items
        ),
        "items": items,
    }


def knowledge_effectiveness_summary(report: dict[str, object]) -> dict[str, int | float]:
    keys = [
        "total_events",
        "adopted_events",
        "used_knowledge_count",
        "usage_customer_count",
        "outcome_customer_count",
        "won_customer_count",
        "lost_customer_count",
        "attributed_deal_amount",
    ]
    return {key: report[key] for key in keys}


def analyze_consultant_knowledge_performance(
    db: Session,
    recorded_by: UUID | None = None,
    start_at: datetime | None = None,
    end_at: datetime | None = None,
    period_key: str = "30d",
    min_sample_size: int = 3,
) -> dict[str, object]:
    report_end_at = end_at or datetime.now(timezone.utc)
    consultants = list_active_workspace_users(
        db,
        workspace_id=get_session_workspace(db),
        roles={UserRole.CONSULTANT},
    )
    if recorded_by:
        consultants = [
            consultant
            for consultant in consultants
            if consultant.user_id == recorded_by
        ]

    event_stmt = select(KnowledgeUsageEvent)
    if recorded_by:
        event_stmt = event_stmt.where(KnowledgeUsageEvent.recorded_by == recorded_by)
    if start_at:
        event_stmt = event_stmt.where(KnowledgeUsageEvent.created_at >= start_at)
    event_stmt = event_stmt.where(KnowledgeUsageEvent.created_at <= report_end_at)
    events = list(db.scalars(event_stmt).all())

    adopted_customer_ids = {
        event.customer_id
        for event in events
        if event.event_type == KnowledgeUsageEventType.ADOPTED and event.customer_id
    }
    outcome_map = {
        outcome.customer_id: outcome
        for outcome in db.scalars(
            select(CustomerConversionOutcome).where(
                CustomerConversionOutcome.customer_id.in_(adopted_customer_ids)
            )
        ).all()
    } if adopted_customer_ids else {}

    grouped: dict[UUID, list[KnowledgeUsageEvent]] = {}
    for event in events:
        grouped.setdefault(event.recorded_by, []).append(event)

    items = []
    for consultant in consultants:
        consultant_events = grouped.get(consultant.user_id, [])
        copied_events = sum(
            event.event_type == KnowledgeUsageEventType.COPIED for event in consultant_events
        )
        adopted_events = sum(
            event.event_type == KnowledgeUsageEventType.ADOPTED for event in consultant_events
        )
        total_events = len(consultant_events)
        adopted_customers = {
            event.customer_id
            for event in consultant_events
            if event.event_type == KnowledgeUsageEventType.ADOPTED and event.customer_id
        }
        outcomes = [outcome_map[customer_id] for customer_id in adopted_customers if customer_id in outcome_map]
        won_count = sum(outcome.status == ConversionOutcomeStatus.WON for outcome in outcomes)
        adoption_rate = round(adopted_events / total_events, 4) if total_events else 0
        won_rate = round(won_count / len(outcomes), 4) if outcomes else 0
        sample_sufficient = total_events >= min_sample_size
        if total_events == 0:
            performance_label = "no_activity"
        elif not sample_sufficient:
            performance_label = "observe_more"
        elif adoption_rate < 0.25:
            performance_label = "low_adoption"
        else:
            performance_label = "active"
        items.append(
            {
                "consultant_id": consultant.user_id,
                "consultant_name": consultant.name,
                "total_events": total_events,
                "copied_events": copied_events,
                "adopted_events": adopted_events,
                "adoption_rate": adoption_rate,
                "used_knowledge_count": len({event.knowledge_id for event in consultant_events}),
                "usage_customer_count": len({event.customer_id for event in consultant_events if event.customer_id}),
                "outcome_customer_count": len(outcomes),
                "won_customer_count": won_count,
                "won_rate": won_rate,
                "sample_sufficient": sample_sufficient,
                "performance_label": performance_label,
            }
        )
    items.sort(key=lambda item: (-int(item["adopted_events"]), -int(item["total_events"]), str(item["consultant_name"])))
    copied_total = sum(item["copied_events"] for item in items)
    adopted_total = sum(item["adopted_events"] for item in items)
    event_total = copied_total + adopted_total
    return {
        "period_key": period_key,
        "start_at": start_at,
        "end_at": report_end_at,
        "total_events": event_total,
        "copied_events": copied_total,
        "adopted_events": adopted_total,
        "adoption_rate": round(adopted_total / event_total, 4) if event_total else 0,
        "items": items,
    }


def list_knowledge_items(
    db: Session,
    item_type: KnowledgeItemType | None = None,
    category: str | None = None,
    grade: str | None = None,
    subject: str | None = None,
    objection: str | None = None,
    keyword: str | None = None,
    is_active: bool | None = True,
    review_status: KnowledgeReviewStatus | None = None,
    limit: int = 100,
) -> list[KnowledgeItem]:
    stmt = select(KnowledgeItem).where(KnowledgeItem.is_deleted.is_(False))
    if item_type:
        stmt = stmt.where(KnowledgeItem.item_type == item_type)
    if category:
        stmt = stmt.where(KnowledgeItem.category.ilike(f"%{category}%"))
    if grade:
        stmt = stmt.where(KnowledgeItem.grade.ilike(f"%{grade}%"))
    if subject:
        stmt = stmt.where(KnowledgeItem.subject.ilike(f"%{subject}%"))
    if objection:
        stmt = stmt.where(KnowledgeItem.objection == objection)
    if is_active is not None:
        stmt = stmt.where(KnowledgeItem.is_active.is_(is_active))
    if review_status:
        stmt = stmt.where(KnowledgeItem.review_status == review_status)
    if keyword:
        pattern = f"%{keyword}%"
        stmt = stmt.where(
            or_(
                KnowledgeItem.title.ilike(pattern),
                KnowledgeItem.category.ilike(pattern),
                KnowledgeItem.topic.ilike(pattern),
                KnowledgeItem.content.ilike(pattern),
                KnowledgeItem.talking_points.ilike(pattern),
                KnowledgeItem.script.ilike(pattern),
            )
        )
    stmt = stmt.order_by(KnowledgeItem.priority.asc(), KnowledgeItem.created_at.desc()).limit(limit)
    return list(db.scalars(stmt).all())


def _contains(haystack: str | None, needle: str | None) -> bool:
    if not haystack or not needle:
        return False
    left = haystack.lower()
    right = needle.lower()
    return right in left or left in right


def _score_item(
    item: KnowledgeItem,
    grade: str | None,
    subject: str | None,
    school_name: str | None,
    objection: str | None,
    keyword: str | None,
) -> int:
    score = 0
    matched_core = False
    if objection and item.objection == objection:
        score += 10
        matched_core = True
    if grade and _contains(item.grade, grade):
        score += 5
        matched_core = True
    if subject and subject != "通用" and _contains(item.subject, subject):
        score += 5
        matched_core = True
    elif subject and subject != "通用" and item.subject == "通用" and matched_core:
        score += 1
    if school_name and _contains(item.school_name, school_name):
        score += 3
        matched_core = True
    if keyword:
        searchable = " ".join(
            filter(
                None,
                [
                    item.title,
                    item.category,
                    item.topic,
                    item.content,
                    item.talking_points,
                    item.script,
                    item.parent_expression,
                ],
            )
        )
        if _contains(searchable, keyword):
            score += 3
            matched_core = True
    if item.item_type == KnowledgeItemType.SALES and objection and item.objection == objection:
        score += 2
    if item.item_type == KnowledgeItemType.SUBJECT and matched_core:
        score += 2
    if item.item_type == KnowledgeItemType.STUDENT_PSYCHOLOGY and matched_core:
        score += 1
    if score > 0 and item.priority == "P0":
        score += 2
    elif score > 0 and item.priority == "P1":
        score += 1
    return score


COURSE_TYPE_TERMS = {
    "group_class": ("班课", "小班", "大班"),
    "one_to_one": ("一对一", "1对1", "一对 1", "1 对 1"),
}


def knowledge_item_matches_course_type(item: KnowledgeItem, course_type: str | None) -> bool:
    text = " ".join(
        value or ""
        for value in [item.title, item.content, item.script, item.talking_points, item.strategy]
    )
    if not course_type or course_type == "undecided":
        return not any(term in text for terms in COURSE_TYPE_TERMS.values() for term in terms)
    return not any(
        term in text
        for candidate_type, terms in COURSE_TYPE_TERMS.items()
        if candidate_type != course_type
        for term in terms
    )


def recommend_knowledge_items(
    db: Session,
    grade: str | None = None,
    subject: str | None = None,
    school_name: str | None = None,
    objection: str | None = None,
    keyword: str | None = None,
    course_type: str | None = None,
    limit: int = 6,
) -> list[KnowledgeItem]:
    candidates = list_knowledge_items(
        db=db,
        is_active=True,
        review_status=KnowledgeReviewStatus.PUBLISHED,
        limit=300,
    )
    scored = [
        (_score_item(item, grade, subject, school_name, objection, keyword), item)
        for item in candidates
    ]
    matched = [
        (score, item)
        for score, item in scored
        if score > 0 and knowledge_item_matches_course_type(item, course_type)
    ]
    matched.sort(key=lambda pair: (-pair[0], pair[1].priority, pair[1].title))
    return [item for _, item in matched[:limit]]


def recommend_for_customer(
    db: Session,
    customer_id: UUID | None,
    followup_id: UUID | None = None,
    grade: str | None = None,
    subject: str | None = None,
    school_name: str | None = None,
    objection: str | None = None,
    keyword: str | None = None,
    limit: int = 6,
) -> list[KnowledgeItem]:
    course_type: str | None = None
    if followup_id:
        followup = db.get(CustomerFollowup, followup_id)
        if followup:
            objection = objection or followup.primary_objection.value
            customer_id = customer_id or followup.customer_id
    if customer_id:
        customer = db.get(Customer, customer_id)
        if customer:
            grade = grade or customer.student_grade
            subject = subject or customer.intent_subject
            school_name = school_name or customer.current_school
            course_type = customer.target_course_type
    return recommend_knowledge_items(
        db=db,
        grade=grade,
        subject=subject,
        school_name=school_name,
        objection=objection,
        keyword=keyword,
        course_type=course_type,
        limit=limit,
    )


def analyze_knowledge_gaps(db: Session) -> dict[str, list[dict[str, object]]]:
    school_rows = db.execute(
        select(Customer.current_school, func.count(Customer.customer_id))
        .where(Customer.is_deleted.is_(False))
        .where(Customer.current_school.is_not(None))
        .where(Customer.current_school != "")
        .group_by(Customer.current_school)
        .order_by(func.count(Customer.customer_id).desc(), Customer.current_school.asc())
    ).all()
    school_gaps = []
    for school_name, customer_count in school_rows:
        has_knowledge = db.scalar(
            select(KnowledgeItem.knowledge_id)
            .where(KnowledgeItem.is_deleted.is_(False))
            .where(KnowledgeItem.is_active.is_(True))
            .where(KnowledgeItem.school_name == school_name)
            .limit(1)
        )
        school_gaps.append(
            {
                "school_name": school_name,
                "customer_count": customer_count,
                "has_knowledge": bool(has_knowledge),
            }
        )

    followup_rows = dict(
        db.execute(
            select(CustomerFollowup.primary_objection, func.count(CustomerFollowup.followup_id))
            .where(CustomerFollowup.customer_id.in_(select(Customer.customer_id)))
            .group_by(CustomerFollowup.primary_objection)
        ).all()
    )
    objection_gaps = []
    for objection in PrimaryObjection:
        followup_count = int(followup_rows.get(objection, 0))
        has_knowledge = db.scalar(
            select(KnowledgeItem.knowledge_id)
            .where(KnowledgeItem.is_deleted.is_(False))
            .where(KnowledgeItem.is_active.is_(True))
            .where(KnowledgeItem.objection == objection.value)
            .limit(1)
        )
        if followup_count or not has_knowledge:
            objection_gaps.append(
                {
                    "objection": objection.value,
                    "followup_count": followup_count,
                    "has_knowledge": bool(has_knowledge),
                }
            )
    def objection_gap_rank(item: dict[str, object]) -> tuple[int, int, str]:
        count = int(item["followup_count"])
        has_knowledge = bool(item["has_knowledge"])
        if count > 0 and not has_knowledge:
            group = 0
        elif count > 0 and has_knowledge:
            group = 1
        elif count == 0 and not has_knowledge:
            group = 2
        else:
            group = 3
        return (group, -count, str(item["objection"]))

    objection_gaps.sort(key=objection_gap_rank)
    return {
        "school_gaps": school_gaps,
        "objection_gaps": objection_gaps,
    }

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.workspace_scope import get_session_workspace
from app.models.appointment import AppointmentStatus, AppointmentType, CustomerAppointment
from app.models.conversion import (
    ConversionOutcomeStatus,
    CustomerConversionOutcome,
    CustomerConversionOutcomeHistory,
)
from app.models.customer import Customer, CustomerStage, CustomerStageLog
from app.models.followup import CustomerFollowup, FollowupResultStatus, PrimaryObjection
from app.models.knowledge_usage import KnowledgeUsageEvent, KnowledgeUsageEventType
from app.models.manual_task import ManualTask, ManualTaskStatus
from app.models.task_resolution import CustomerTaskResolution, TaskResolutionStatus
from app.core.workspace_context import WorkspaceActor
from app.models.user import User, UserRole
from app.services.data_quality_service import analyze_data_quality
from app.services.task_service import appointment_recovery_task_id, build_task_center
from app.services.knowledge_service import (
    analyze_knowledge_effectiveness,
    analyze_knowledge_gaps,
    knowledge_effectiveness_summary,
)
from app.services.workspace_service import list_active_workspace_users


STAGE_LABELS = {
    "new_lead": "新线索",
    "first_contact": "首次接触",
    "contacted_wait_invite": "待邀约",
    "contacted_wait_trial": "已沟通待试听",
    "invited_wait_visit": "待到访",
    "visited_wait_trial": "待试听",
    "trial_wait_plan": "待方案",
    "quoted_wait_close": "待成交",
    "won": "已成交",
    "paused": "暂缓",
    "lost": "已流失",
}

OBJECTION_LABELS = {
    "price_high": "价格太高",
    "studying_elsewhere": "已在别家",
    "distance_far": "距离太远",
    "schedule_conflict": "时间不合适",
    "need_consideration": "考虑一下",
    "child_unwilling": "孩子不愿意",
    "effect_uncertain": "效果不确定",
    "consultant_not_trusted": "专业信任不足",
    "progress_mismatch_need_custom_class": "进度不匹配",
    "demand_not_urgent": "需求不紧急",
    "just_asking": "仅咨询了解",
    "insufficient_information": "信息不足",
    "other": "其他（自定义）",
}

FUNNEL_GROUPS = [
    ("new", "新线索", {CustomerStage.NEW_LEAD, CustomerStage.FIRST_CONTACT}),
    ("contacted", "已联系", {CustomerStage.CONTACTED_WAIT_INVITE}),
    ("invited", "已邀约", {CustomerStage.INVITED_WAIT_VISIT, CustomerStage.CONTACTED_WAIT_TRIAL}),
    ("visited", "已到访", {CustomerStage.VISITED_WAIT_TRIAL}),
    ("trial", "已试听", {CustomerStage.TRIAL_WAIT_PLAN}),
    ("closing", "待成交", {CustomerStage.QUOTED_WAIT_CLOSE}),
    ("won", "已成交", {CustomerStage.WON}),
]

RECOVERY_STATUSES = {
    AppointmentStatus.NO_SHOW,
    AppointmentStatus.CANCELLED,
    AppointmentStatus.RESCHEDULED,
}

CHINA_TZ = timezone(timedelta(hours=8))

PROGRESS_STAGE_RANK = {
    CustomerStage.NEW_LEAD: 0,
    CustomerStage.FIRST_CONTACT: 0,
    CustomerStage.CONTACTED_WAIT_INVITE: 1,
    CustomerStage.CONTACTED_WAIT_TRIAL: 2,
    CustomerStage.INVITED_WAIT_VISIT: 2,
    CustomerStage.VISITED_WAIT_TRIAL: 3,
    CustomerStage.TRIAL_WAIT_PLAN: 4,
    CustomerStage.QUOTED_WAIT_CLOSE: 5,
    CustomerStage.WON: 6,
}

CONVERSION_MILESTONES = [
    ("contacted", "新线索→已联系", 1),
    ("invited", "已联系→已邀约", 2),
    ("visited", "已邀约→已到访", 3),
    ("trial", "已到访→已试听", 4),
    ("quoted", "已试听→已报价", 5),
    ("won", "已报价→已成交", 6),
]


def _naive_datetime(value: datetime | None) -> datetime | None:
    return value.replace(tzinfo=None) if value else None


def _utc_datetime(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def get_conversion_history(db: Session, current_user: User, days: int = 30) -> dict:
    now_local = datetime.now(CHINA_TZ)
    cohort_start_local = (now_local - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    cohort_start_utc = cohort_start_local.astimezone(timezone.utc)
    cohort_end_utc = now_local.astimezone(timezone.utc)

    customer_stmt = select(Customer).where(
        Customer.is_deleted.is_(False),
        Customer.created_at >= cohort_start_utc,
        Customer.created_at <= cohort_end_utc,
    )
    customers = list(db.scalars(_customer_scope(customer_stmt, current_user)).all())
    customer_ids = [customer.customer_id for customer in customers]
    logs = []
    if customer_ids:
        logs = list(
            db.scalars(
                select(CustomerStageLog)
                .where(
                    CustomerStageLog.customer_id.in_(customer_ids),
                    CustomerStageLog.created_at <= cohort_end_utc,
                )
                .order_by(CustomerStageLog.created_at.asc())
            ).all()
        )

    logs_by_customer: dict = {}
    for log in logs:
        logs_by_customer.setdefault(log.customer_id, []).append(log)

    reached_counts = {rank: 0 for rank in range(7)}
    for customer in customers:
        reached_rank = PROGRESS_STAGE_RANK.get(customer.current_stage, 0)
        for log in logs_by_customer.get(customer.customer_id, []):
            reached_rank = max(
                reached_rank,
                PROGRESS_STAGE_RANK.get(log.from_stage, 0),
                PROGRESS_STAGE_RANK.get(log.to_stage, 0),
            )
        for rank in range(reached_rank + 1):
            reached_counts[rank] += 1

    stage_rates = []
    for key, label, rank in CONVERSION_MILESTONES:
        reached = reached_counts[rank]
        previous_reached = reached_counts[rank - 1]
        stage_rates.append(
            {
                "key": key,
                "label": label,
                "reached": reached,
                "previous_reached": previous_reached,
                "from_previous_rate": _rate(reached, previous_reached),
                "from_lead_rate": _rate(reached, len(customers)),
            }
        )

    first_week_local = (cohort_start_local - timedelta(days=cohort_start_local.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    week_count = ((now_local.date() - first_week_local.date()).days // 7) + 1
    trend_sets = [
        {"new_customers": set(), "invited": set(), "visited": set(), "trial": set(), "won": set()}
        for _ in range(week_count)
    ]

    def week_index(value: datetime) -> int:
        local_value = _utc_datetime(value).astimezone(CHINA_TZ)
        return (local_value.date() - first_week_local.date()).days // 7

    for customer in customers:
        index = week_index(customer.created_at)
        if 0 <= index < week_count:
            trend_sets[index]["new_customers"].add(customer.customer_id)

    trend_stage_keys = {
        CustomerStage.CONTACTED_WAIT_TRIAL: "invited",
        CustomerStage.INVITED_WAIT_VISIT: "invited",
        CustomerStage.VISITED_WAIT_TRIAL: "visited",
        CustomerStage.TRIAL_WAIT_PLAN: "trial",
        CustomerStage.WON: "won",
    }
    for log in logs:
        if _utc_datetime(log.created_at) < cohort_start_utc:
            continue
        key = trend_stage_keys.get(log.to_stage)
        if not key:
            continue
        index = week_index(log.created_at)
        if 0 <= index < week_count:
            trend_sets[index][key].add(log.customer_id)

    trend = []
    for index, values in enumerate(trend_sets):
        week_start = first_week_local + timedelta(days=index * 7)
        trend.append(
            {
                "week_start": week_start.date().isoformat(),
                "week_label": week_start.strftime("%m/%d"),
                **{key: len(ids) for key, ids in values.items()},
            }
        )

    log_customer_count = len(logs_by_customer)
    return {
        "period_days": days,
        "cohort_start": cohort_start_local.date().isoformat(),
        "cohort_end": now_local.date().isoformat(),
        "cohort_size": len(customers),
        "stage_log_customer_count": log_customer_count,
        "stage_log_coverage_rate": _rate(log_customer_count, len(customers)),
        "sample_sufficient": len(customers) >= 10,
        "trend": trend,
        "stage_rates": stage_rates,
    }


def get_appointment_recovery_tracking(db: Session) -> dict:
    rows = db.execute(
        select(CustomerAppointment, Customer, User)
        .join(Customer, Customer.customer_id == CustomerAppointment.customer_id)
        .join(User, User.user_id == CustomerAppointment.consultant_id)
        .where(
            CustomerAppointment.status.in_(RECOVERY_STATUSES),
            Customer.is_deleted.is_(False),
        )
        .order_by(CustomerAppointment.scheduled_at.desc())
    ).all()
    task_ids = [appointment_recovery_task_id(appointment) for appointment, _, _ in rows]
    resolutions_by_task: dict[str, CustomerTaskResolution] = {}
    if task_ids:
        resolutions = db.scalars(
            select(CustomerTaskResolution)
            .where(
                CustomerTaskResolution.task_type == "appointment_recovery",
                CustomerTaskResolution.task_id.in_(task_ids),
            )
            .order_by(CustomerTaskResolution.updated_at.desc())
        ).all()
        for resolution in resolutions:
            resolutions_by_task.setdefault(resolution.task_id, resolution)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    items = []
    for appointment, customer, consultant in rows:
        task_id = appointment_recovery_task_id(appointment)
        resolution = resolutions_by_task.get(task_id)
        tracking_status = "pending"
        if resolution and resolution.status == TaskResolutionStatus.RESOLVED:
            tracking_status = "resolved"
        elif resolution and resolution.status == TaskResolutionStatus.DEFERRED:
            resume_at = _naive_datetime(resolution.resume_at)
            tracking_status = "deferred" if resume_at and resume_at > now else "pending"
        items.append(
            {
                "appointment_id": appointment.appointment_id,
                "task_id": task_id,
                "customer_id": customer.customer_id,
                "consultant_id": consultant.user_id,
                "consultant_name": consultant.name,
                "parent_name": customer.parent_name,
                "student_grade": customer.student_grade,
                "intent_subject": customer.intent_subject,
                "appointment_status": appointment.status.value,
                "scheduled_at": appointment.scheduled_at,
                "tracking_status": tracking_status,
                "notes": resolution.notes if resolution else None,
                "resume_at": resolution.resume_at if resolution else None,
                "updated_at": (resolution.updated_at or resolution.created_at) if resolution else appointment.updated_at,
            }
        )

    status_rank = {"pending": 0, "deferred": 1, "resolved": 2}
    items.sort(
        key=lambda item: (
            status_rank[item["tracking_status"]],
            -(_naive_datetime(item["updated_at"]) or datetime(1970, 1, 1)).timestamp(),
        )
    )
    return {
        "total": len(items),
        "pending": sum(1 for item in items if item["tracking_status"] == "pending"),
        "deferred": sum(1 for item in items if item["tracking_status"] == "deferred"),
        "resolved": sum(1 for item in items if item["tracking_status"] == "resolved"),
        "items": items[:80],
    }


def _customer_scope(stmt, current_user: User):
    if current_user.role == UserRole.CONSULTANT:
        return stmt.where(Customer.owner_id == current_user.user_id)
    return stmt


def _followup_scope(stmt, current_user: User):
    customer_ids = select(Customer.customer_id).where(Customer.is_deleted.is_(False))
    if current_user.role == UserRole.CONSULTANT:
        customer_ids = customer_ids.where(Customer.owner_id == current_user.user_id)
    return stmt.where(CustomerFollowup.customer_id.in_(customer_ids))


def _outcome_scope(stmt, current_user: User):
    if current_user.role == UserRole.CONSULTANT:
        return stmt.join(Customer, Customer.customer_id == CustomerConversionOutcome.customer_id).where(
            Customer.owner_id == current_user.user_id
        )
    return stmt


def _outcome_history_scope(stmt, current_user: User):
    if current_user.role == UserRole.CONSULTANT:
        return stmt.join(Customer, Customer.customer_id == CustomerConversionOutcomeHistory.customer_id).where(
            Customer.owner_id == current_user.user_id
        )
    return stmt


def _appointment_scope(stmt, current_user: User):
    customer_ids = select(Customer.customer_id).where(Customer.is_deleted.is_(False))
    if current_user.role == UserRole.CONSULTANT:
        customer_ids = customer_ids.where(Customer.owner_id == current_user.user_id)
    return stmt.where(CustomerAppointment.customer_id.in_(customer_ids))


def _count_customers(db: Session, current_user: User, stage: CustomerStage | None = None) -> int:
    stmt = select(func.count(Customer.customer_id)).where(Customer.is_deleted.is_(False))
    if stage:
        stmt = stmt.where(Customer.current_stage == stage)
    stmt = _customer_scope(stmt, current_user)
    return int(db.scalar(stmt) or 0)


def _rate(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return round(numerator / denominator, 4)


def _risk_level(high_tasks: int, overdue_tasks: int, recovery_count: int) -> str:
    if high_tasks >= 6 or overdue_tasks >= 5:
        return "high"
    if high_tasks >= 3 or overdue_tasks >= 2 or recovery_count >= 2:
        return "medium"
    return "low"


def _risk_suggestion(risk: str, overdue_tasks: int, recovery_count: int, valid_contact_rate: float) -> str:
    if risk == "high":
        return "任务压力偏高，建议主管先协助清理超期客户，并抽查最近跟进质量。"
    if recovery_count:
        return "存在邀约变动后的挽回任务，建议优先确认爽约/取消真实原因。"
    if valid_contact_rate < 0.6:
        return "有效沟通率偏低，建议复盘触达时段、开场话术和客户筛选。"
    return "当前节奏相对稳定，重点推进待方案和待成交客户。"


def _stage_distribution(db: Session, current_user: User) -> list[dict[str, int | str]]:
    stmt = (
        select(Customer.current_stage, func.count(Customer.customer_id))
        .where(Customer.is_deleted.is_(False))
        .group_by(Customer.current_stage)
    )
    stmt = _customer_scope(stmt, current_user)
    rows = db.execute(stmt).all()
    return [
        {"key": stage.value, "label": STAGE_LABELS.get(stage.value, stage.value), "count": int(count)}
        for stage, count in rows
    ]


def _conversion_funnel(db: Session, current_user: User) -> list[dict[str, int | str]]:
    stmt = (
        select(Customer.current_stage, func.count(Customer.customer_id))
        .where(Customer.is_deleted.is_(False))
        .group_by(Customer.current_stage)
    )
    counts = {stage: int(count) for stage, count in db.execute(_customer_scope(stmt, current_user)).all()}
    return [
        {
            "key": key,
            "label": label,
            "count": sum(counts.get(stage, 0) for stage in stages),
        }
        for key, label, stages in FUNNEL_GROUPS
    ]


def _weekly_appointment_summary(db: Session, current_user: User) -> dict:
    china_tz = timezone(timedelta(hours=8))
    now_local = datetime.now(china_tz)
    week_start_local = (now_local - timedelta(days=now_local.weekday())).replace(
        hour=0,
        minute=0,
        second=0,
        microsecond=0,
    )
    week_end_local = week_start_local + timedelta(days=7)
    stmt = select(CustomerAppointment).where(
        CustomerAppointment.scheduled_at >= week_start_local.astimezone(timezone.utc),
        CustomerAppointment.scheduled_at < week_end_local.astimezone(timezone.utc),
    )
    appointments = list(db.scalars(_appointment_scope(stmt, current_user)).all())
    status_counts = {
        status: sum(appointment.status == status for appointment in appointments)
        for status in AppointmentStatus
    }
    success_count = status_counts[AppointmentStatus.ARRIVED] + status_counts[AppointmentStatus.COMPLETED]
    result_count = sum(
        status_counts[status]
        for status in [
            AppointmentStatus.ARRIVED,
            AppointmentStatus.COMPLETED,
            AppointmentStatus.NO_SHOW,
            AppointmentStatus.CANCELLED,
            AppointmentStatus.RESCHEDULED,
        ]
    )
    return {
        "week_start": week_start_local.date().isoformat(),
        "week_end": (week_end_local - timedelta(days=1)).date().isoformat(),
        "total": len(appointments),
        "visit_total": sum(item.appointment_type == AppointmentType.VISIT for item in appointments),
        "trial_total": sum(item.appointment_type == AppointmentType.TRIAL for item in appointments),
        "scheduled": status_counts[AppointmentStatus.SCHEDULED],
        "arrived": status_counts[AppointmentStatus.ARRIVED],
        "completed": status_counts[AppointmentStatus.COMPLETED],
        "no_show": status_counts[AppointmentStatus.NO_SHOW],
        "cancelled": status_counts[AppointmentStatus.CANCELLED],
        "rescheduled": status_counts[AppointmentStatus.RESCHEDULED],
        "result_count": result_count,
        "success_count": success_count,
        "success_rate": _rate(success_count, result_count),
    }


def _objection_distribution(
    db: Session,
    current_user: User,
    start_at: datetime | None = None,
) -> list[dict[str, int | str]]:
    stmt = select(CustomerFollowup.primary_objection, func.count(CustomerFollowup.followup_id)).group_by(
        CustomerFollowup.primary_objection
    )
    if start_at:
        stmt = stmt.where(CustomerFollowup.followup_time >= start_at)
    stmt = _followup_scope(stmt, current_user)
    rows = db.execute(stmt).all()
    items = [
        {"key": objection.value, "label": OBJECTION_LABELS.get(objection.value, objection.value), "count": int(count)}
        for objection, count in rows
    ]
    items.sort(key=lambda item: -int(item["count"]))
    return items


def _loss_reason_distribution(
    db: Session,
    current_user: User,
    start_at: datetime | None = None,
) -> list[dict[str, int | str]]:
    stmt = (
        select(CustomerConversionOutcome.loss_reason, func.count(CustomerConversionOutcome.outcome_id))
        .where(CustomerConversionOutcome.status == ConversionOutcomeStatus.LOST)
        .where(CustomerConversionOutcome.loss_reason.is_not(None))
        .where(CustomerConversionOutcome.loss_reason != "")
        .group_by(CustomerConversionOutcome.loss_reason)
        .order_by(func.count(CustomerConversionOutcome.outcome_id).desc())
    )
    if start_at:
        stmt = stmt.where(CustomerConversionOutcome.updated_at >= start_at)
    stmt = _outcome_scope(stmt, current_user)
    rows = db.execute(stmt).all()
    counts = {reason: int(count) for reason, count in rows}

    history_stmt = (
        select(
            CustomerConversionOutcomeHistory.loss_reason,
            func.count(CustomerConversionOutcomeHistory.history_id),
        )
        .where(CustomerConversionOutcomeHistory.status == ConversionOutcomeStatus.LOST)
        .where(CustomerConversionOutcomeHistory.loss_reason.is_not(None))
        .where(CustomerConversionOutcomeHistory.loss_reason != "")
        .group_by(CustomerConversionOutcomeHistory.loss_reason)
    )
    if start_at:
        history_stmt = history_stmt.where(CustomerConversionOutcomeHistory.outcome_updated_at >= start_at)
    history_rows = db.execute(_outcome_history_scope(history_stmt, current_user)).all()
    for reason, count in history_rows:
        counts[reason] = counts.get(reason, 0) + int(count)
    return [
        {"key": reason, "label": reason, "count": count}
        for reason, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]


def _action_suggestions(
    total_customers: int,
    trust_risk_count: int,
    school_gap_count: int,
    knowledge_gap_count: int,
    objection_distribution: list[dict[str, int | str]],
) -> list[str]:
    if not total_customers:
        return ["当前暂无客户，请先新建或导入客户；形成真实跟进后再生成经营判断。"]
    suggestions = []
    if trust_risk_count:
        suggestions.append("专业信任不足仍是重点风险，建议优先复盘学科解释和测评价值话术。")
    if school_gap_count:
        suggestions.append("客户池里存在未补充资料的学校，建议先补高频学校信息。")
    if knowledge_gap_count:
        suggestions.append("知识库仍有话术或学校资料缺口，建议从缺口看板生成模板后补全。")
    if objection_distribution:
        top = objection_distribution[0]
        suggestions.append(f"当前最高频抗拒点是“{top['label']}”，建议主管抽样复盘最近跟进记录。")
    if not suggestions:
        suggestions.append("当前数据较少，建议先积累更多有效跟进记录，再做复盘判断。")
    return suggestions[:4]


def _period_action_suggestions(
    period_label: str,
    total_followups: int,
    valid_contact_rate: float,
    visit_intent_count: int,
    trial_intent_count: int,
    overdue_followup_count: int,
    lost_count: int,
    top_objection: dict[str, int | str] | None,
) -> list[str]:
    if not total_followups:
        suggestions = [f"{period_label}暂无跟进记录，先按待办完成重点客户触达，数据形成后再判断转化问题。"]
        if lost_count:
            suggestions.append(f"该周期登记了 {lost_count} 个流失结果，建议核对流失原因和是否可重新激活。")
        return suggestions

    suggestions = []
    if valid_contact_rate < 0.6:
        suggestions.append("有效沟通率偏低，建议检查触达时段、联系方式和首次开场，优先提升接通后的有效交流。")
    if top_objection:
        suggestions.append(f"“{top_objection['label']}”是该周期最高频抗拒点，建议抽查对应记录并统一下一轮应对口径。")
    if overdue_followup_count:
        suggestions.append(f"当前有 {overdue_followup_count} 个客户的最近跟进计划已超期，建议先处理超期名单再新增低优先级任务。")
    if visit_intent_count == 0:
        suggestions.append("尚未形成到访意向，建议把下一次沟通目标收窄到预约测评或校区面谈。")
    elif trial_intent_count == 0:
        suggestions.append("已有到访意向但未形成试听意向，建议提前讲清测评后的课程方案和试听价值。")
    if lost_count:
        suggestions.append(f"该周期记录了 {lost_count} 次流失结果，建议逐条确认真实原因和后续是否可重新激活。")
    if not suggestions:
        suggestions.append("该周期跟进节奏和有效沟通较稳定，下一步重点推进已表达意向的客户到访与试听。")
    return suggestions[:3]


def _overdue_latest_followups(
    db: Session,
    current_user: User,
    start_at: datetime,
    end_at: datetime,
) -> int:
    stmt = select(CustomerFollowup).order_by(
        CustomerFollowup.customer_id,
        CustomerFollowup.followup_time.desc(),
    ).join(Customer, Customer.customer_id == CustomerFollowup.customer_id).where(
        Customer.is_deleted.is_(False),
        Customer.current_stage.notin_([CustomerStage.WON, CustomerStage.PAUSED, CustomerStage.LOST]),
    )
    rows = db.scalars(_followup_scope(stmt, current_user)).all()
    latest_by_customer = {}
    for followup in rows:
        latest_by_customer.setdefault(followup.customer_id, followup)

    overdue_count = 0
    for followup in latest_by_customer.values():
        followup_time = followup.followup_time
        if followup_time.tzinfo is None:
            followup_time = followup_time.replace(tzinfo=timezone.utc)
        if followup_time < start_at or followup_time > end_at:
            continue
        if followup.result_status in {
            FollowupResultStatus.WON,
            FollowupResultStatus.LOST,
            FollowupResultStatus.PAUSED,
        }:
            continue
        deadline = followup.next_followup_at
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=timezone.utc)
        if deadline < end_at:
            overdue_count += 1
    return overdue_count


def _period_review(
    db: Session,
    current_user: User,
    period_key: str,
    period_label: str,
    days: int,
    end_at: datetime,
) -> dict:
    start_at = end_at - timedelta(days=days)

    def count_where(*conditions) -> int:
        stmt = select(func.count(CustomerFollowup.followup_id)).where(
            CustomerFollowup.followup_time >= start_at,
            CustomerFollowup.followup_time <= end_at,
            *conditions,
        )
        return int(db.scalar(_followup_scope(stmt, current_user)) or 0)

    total_followups = count_where()
    valid_followups = count_where(CustomerFollowup.is_valid_contact.is_(True))
    visit_intent_count = count_where(CustomerFollowup.willing_to_visit.is_(True))
    trial_intent_count = count_where(CustomerFollowup.willing_to_trial.is_(True))
    overdue_followup_count = _overdue_latest_followups(
        db=db,
        current_user=current_user,
        start_at=start_at,
        end_at=end_at,
    )
    lost_stmt = select(func.count(CustomerConversionOutcome.outcome_id)).where(
        CustomerConversionOutcome.status == ConversionOutcomeStatus.LOST,
        CustomerConversionOutcome.updated_at >= start_at,
        CustomerConversionOutcome.updated_at <= end_at,
    )
    lost_count = int(db.scalar(_outcome_scope(lost_stmt, current_user)) or 0)
    lost_history_stmt = select(func.count(CustomerConversionOutcomeHistory.history_id)).where(
        CustomerConversionOutcomeHistory.status == ConversionOutcomeStatus.LOST,
        CustomerConversionOutcomeHistory.outcome_updated_at >= start_at,
        CustomerConversionOutcomeHistory.outcome_updated_at <= end_at,
    )
    lost_count += int(db.scalar(_outcome_history_scope(lost_history_stmt, current_user)) or 0)
    trust_risk_count = count_where(
        CustomerFollowup.primary_objection == PrimaryObjection.CONSULTANT_NOT_TRUSTED
    )
    objections = _objection_distribution(db, current_user, start_at=start_at)
    top_objection = objections[0] if objections else None
    valid_contact_rate = _rate(valid_followups, total_followups)

    return {
        "period_key": period_key,
        "period_label": period_label,
        "start_at": start_at.isoformat(),
        "end_at": end_at.isoformat(),
        "total_followups": total_followups,
        "valid_followups": valid_followups,
        "valid_contact_rate": valid_contact_rate,
        "visit_intent_count": visit_intent_count,
        "trial_intent_count": trial_intent_count,
        "overdue_followup_count": overdue_followup_count,
        "lost_count": lost_count,
        "trust_risk_count": trust_risk_count,
        "top_objection": top_objection,
        "loss_reason_distribution": _loss_reason_distribution(db, current_user, start_at=start_at),
        "action_suggestions": _period_action_suggestions(
            period_label=period_label,
            total_followups=total_followups,
            valid_contact_rate=valid_contact_rate,
            visit_intent_count=visit_intent_count,
            trial_intent_count=trial_intent_count,
            overdue_followup_count=overdue_followup_count,
            lost_count=lost_count,
            top_objection=top_objection,
        ),
    }


def get_dashboard_overview(db: Session, current_user: User) -> dict:
    total_customers = _count_customers(db, current_user)
    won_customers = _count_customers(db, current_user, CustomerStage.WON)
    lost_customers = _count_customers(db, current_user, CustomerStage.LOST)
    active_customers = max(total_customers - won_customers - lost_customers, 0)

    total_followups_stmt = select(func.count(CustomerFollowup.followup_id))
    valid_followups_stmt = select(func.count(CustomerFollowup.followup_id)).where(CustomerFollowup.is_valid_contact.is_(True))
    visit_intent_stmt = select(func.count(CustomerFollowup.followup_id)).where(CustomerFollowup.willing_to_visit.is_(True))
    trial_intent_stmt = select(func.count(CustomerFollowup.followup_id)).where(CustomerFollowup.willing_to_trial.is_(True))
    trust_risk_stmt = select(func.count(CustomerFollowup.followup_id)).where(
        CustomerFollowup.primary_objection == PrimaryObjection.CONSULTANT_NOT_TRUSTED
    )

    total_followups = int(db.scalar(_followup_scope(total_followups_stmt, current_user)) or 0)
    valid_followups = int(db.scalar(_followup_scope(valid_followups_stmt, current_user)) or 0)
    visit_intent_count = int(db.scalar(_followup_scope(visit_intent_stmt, current_user)) or 0)
    trial_intent_count = int(db.scalar(_followup_scope(trial_intent_stmt, current_user)) or 0)
    trust_risk_count = int(db.scalar(_followup_scope(trust_risk_stmt, current_user)) or 0)

    gaps = analyze_knowledge_gaps(db)
    school_gap_count = sum(1 for item in gaps["school_gaps"] if not item["has_knowledge"])
    objection_gap_count = sum(
        1
        for item in gaps["objection_gaps"]
        if int(item["followup_count"]) > 0 and not item["has_knowledge"]
    )
    knowledge_gap_count = school_gap_count + objection_gap_count
    objection_distribution = _objection_distribution(db, current_user)
    review_end_at = datetime.now(timezone.utc)
    effectiveness_report = analyze_knowledge_effectiveness(
        db=db,
        recorded_by=current_user.user_id if current_user.role == UserRole.CONSULTANT else None,
        start_at=review_end_at - timedelta(days=30),
        end_at=review_end_at,
        period_key="30d",
    )
    data_quality_report = analyze_data_quality(
        db=db,
        owner_id=current_user.user_id if current_user.role == UserRole.CONSULTANT else None,
    )

    return {
        "total_customers": total_customers,
        "active_customers": active_customers,
        "won_customers": won_customers,
        "lost_customers": lost_customers,
        "total_followups": total_followups,
        "valid_followups": valid_followups,
        "valid_contact_rate": _rate(valid_followups, total_followups),
        "visit_intent_count": visit_intent_count,
        "trial_intent_count": trial_intent_count,
        "trust_risk_count": trust_risk_count,
        "knowledge_gap_count": knowledge_gap_count,
        "school_gap_count": school_gap_count,
        "stage_distribution": _stage_distribution(db, current_user),
        "objection_distribution": objection_distribution,
        "loss_reason_distribution": _loss_reason_distribution(db, current_user),
        "action_suggestions": _action_suggestions(
            total_customers=total_customers,
            trust_risk_count=trust_risk_count,
            school_gap_count=school_gap_count,
            knowledge_gap_count=knowledge_gap_count,
            objection_distribution=objection_distribution,
        ),
        "weekly_review": _period_review(
            db=db,
            current_user=current_user,
            period_key="week",
            period_label="近 7 天",
            days=7,
            end_at=review_end_at,
        ),
        "monthly_review": _period_review(
            db=db,
            current_user=current_user,
            period_key="month",
            period_label="近 30 天",
            days=30,
            end_at=review_end_at,
        ),
        "knowledge_effectiveness": knowledge_effectiveness_summary(effectiveness_report),
        "data_quality": data_quality_report["summary"],
        "weekly_appointments": _weekly_appointment_summary(db, current_user),
        "conversion_funnel": _conversion_funnel(db, current_user),
    }


def get_manager_dashboard(db: Session, current_user: WorkspaceActor) -> dict:
    sales_members = list_active_workspace_users(
        db,
        workspace_id=get_session_workspace(db),
        roles={
            UserRole.CONSULTANT,
            UserRole.CONSULTANT_MANAGER,
            UserRole.PRINCIPAL,
        },
    )
    if current_user.role == UserRole.CONSULTANT:
        consultants = [current_user]
    else:
        consultants = list_active_workspace_users(
            db,
            workspace_id=get_session_workspace(db),
            roles={UserRole.CONSULTANT},
        )

    items = []
    for consultant in consultants:
        customer_count_stmt = select(func.count(Customer.customer_id)).where(
            Customer.is_deleted.is_(False),
            Customer.owner_id == consultant.user_id,
        )
        total_customers = int(db.scalar(customer_count_stmt) or 0)
        won_customers = int(
            db.scalar(customer_count_stmt.where(Customer.current_stage == CustomerStage.WON)) or 0
        )
        lost_customers = int(
            db.scalar(customer_count_stmt.where(Customer.current_stage == CustomerStage.LOST)) or 0
        )
        active_customers = max(total_customers - won_customers - lost_customers, 0)

        total_followups = int(
            db.scalar(
                select(func.count(CustomerFollowup.followup_id)).where(
                    CustomerFollowup.consultant_id == consultant.user_id
                )
            )
            or 0
        )
        valid_followups = int(
            db.scalar(
                select(func.count(CustomerFollowup.followup_id)).where(
                    CustomerFollowup.consultant_id == consultant.user_id,
                    CustomerFollowup.is_valid_contact.is_(True),
                )
            )
            or 0
        )

        appointment_total = int(
            db.scalar(
                select(func.count(CustomerAppointment.appointment_id)).where(
                    CustomerAppointment.consultant_id == consultant.user_id
                )
            )
            or 0
        )
        appointment_success_count = int(
            db.scalar(
                select(func.count(CustomerAppointment.appointment_id)).where(
                    CustomerAppointment.consultant_id == consultant.user_id,
                    CustomerAppointment.status.in_([AppointmentStatus.ARRIVED, AppointmentStatus.COMPLETED]),
                )
            )
            or 0
        )

        task_center = build_task_center(db=db, current_user=consultant)
        appointment_recovery_count = task_center.appointment_recovery_count
        risk = _risk_level(
            high_tasks=task_center.high_count,
            overdue_tasks=task_center.overdue_count,
            recovery_count=appointment_recovery_count,
        )
        valid_rate = _rate(valid_followups, total_followups)
        consultant_quality = analyze_data_quality(db=db, owner_id=consultant.user_id)["summary"]
        items.append(
            {
                "consultant_id": str(consultant.user_id),
                "consultant_name": consultant.name,
                "total_customers": total_customers,
                "active_customers": active_customers,
                "won_customers": won_customers,
                "lost_customers": lost_customers,
                "total_followups": total_followups,
                "valid_followups": valid_followups,
                "valid_contact_rate": valid_rate,
                "total_tasks": task_center.total,
                "high_tasks": task_center.high_count,
                "overdue_tasks": task_center.overdue_count,
                "appointment_total": appointment_total,
                "appointment_recovery_count": appointment_recovery_count,
                "appointment_success_count": appointment_success_count,
                "data_quality_issue_count": consultant_quality["total_issue_count"],
                "missing_outcome_count": consultant_quality["missing_outcome_count"],
                "risk_level": risk,
                "suggestion": _risk_suggestion(
                    risk=risk,
                    overdue_tasks=task_center.overdue_count,
                    recovery_count=appointment_recovery_count,
                    valid_contact_rate=valid_rate,
                ),
            }
        )

    items.sort(key=lambda item: ({"high": 0, "medium": 1, "low": 2}[item["risk_level"]], -item["overdue_tasks"]))
    effectiveness_report = analyze_knowledge_effectiveness(
        db=db,
        end_at=datetime.now(timezone.utc),
        period_key="all",
    )
    data_quality_report = analyze_data_quality(db=db)
    total_customers = _count_customers(db, current_user)
    won_customers = _count_customers(db, current_user, CustomerStage.WON)
    lost_customers = _count_customers(db, current_user, CustomerStage.LOST)
    total_followups = int(
        db.scalar(
            _followup_scope(
                select(func.count(CustomerFollowup.followup_id)),
                current_user,
            )
        )
        or 0
    )
    valid_followups = int(
        db.scalar(
            _followup_scope(
                select(func.count(CustomerFollowup.followup_id)).where(
                    CustomerFollowup.is_valid_contact.is_(True)
                ),
                current_user,
            )
        )
        or 0
    )
    appointment_total = int(
        db.scalar(
            _appointment_scope(
                select(func.count(CustomerAppointment.appointment_id)),
                current_user,
            )
        )
        or 0
    )
    appointment_success_count = int(
        db.scalar(
            _appointment_scope(
                select(func.count(CustomerAppointment.appointment_id)).where(
                    CustomerAppointment.status.in_(
                        [AppointmentStatus.ARRIVED, AppointmentStatus.COMPLETED]
                    )
                ),
                current_user,
            )
        )
        or 0
    )
    appointment_result_count = int(
        db.scalar(
            _appointment_scope(
                select(func.count(CustomerAppointment.appointment_id)).where(
                    CustomerAppointment.status.in_(
                        [
                            AppointmentStatus.ARRIVED,
                            AppointmentStatus.COMPLETED,
                            AppointmentStatus.NO_SHOW,
                            AppointmentStatus.CANCELLED,
                        ]
                    )
                ),
                current_user,
            )
        )
        or 0
    )
    total_deal_amount = float(
        db.scalar(
            _outcome_scope(
                select(func.coalesce(func.sum(CustomerConversionOutcome.deal_amount), 0)).where(
                    CustomerConversionOutcome.status == ConversionOutcomeStatus.WON
                ),
                current_user,
            )
        )
        or 0
    )
    overall_tasks = build_task_center(db=db, current_user=current_user)
    return {
        "total_consultants": len(items),
        "total_sales_members": len(sales_members),
        "total_customers": total_customers,
        "active_customers": max(total_customers - won_customers - lost_customers, 0),
        "won_customers": won_customers,
        "lost_customers": lost_customers,
        "total_followups": total_followups,
        "valid_followups": valid_followups,
        "valid_contact_rate": _rate(valid_followups, total_followups),
        "total_tasks": overall_tasks.total,
        "high_tasks": overall_tasks.high_count,
        "overdue_tasks": overall_tasks.overdue_count,
        "appointment_total": appointment_total,
        "appointment_result_count": appointment_result_count,
        "appointment_success_count": appointment_success_count,
        "appointment_success_rate": _rate(appointment_success_count, appointment_result_count),
        "appointment_recovery_count": overall_tasks.appointment_recovery_count,
        "total_deal_amount": total_deal_amount,
        "items": items,
        "knowledge_effectiveness": knowledge_effectiveness_summary(effectiveness_report),
        "data_quality": data_quality_report["summary"],
        "weekly_appointments": _weekly_appointment_summary(db, current_user),
        "conversion_funnel": _conversion_funnel(db, current_user),
    }


def get_capability_issue_tracking(db: Session) -> dict:
    consultants = list_active_workspace_users(
        db,
        workspace_id=get_session_workspace(db),
        roles={UserRole.CONSULTANT},
    )
    now = datetime.now(timezone.utc)
    category_meta = {
        "followup_discipline": (
            "跟进记录规范",
            "跟进记录存在缺项",
            "抽查并补齐沟通摘要、下一步动作和下次跟进时间。",
        ),
        "outcome_management": (
            "客户结果管理",
            "客户结果登记不完整",
            "核对结束转化的客户，补齐成交、流失或暂缓结果。",
        ),
        "pipeline_progress": (
            "客户推进能力",
            "客户阶段长期未推进",
            "复盘停滞客户的真实顾虑，明确下一次推进动作或登记最终结果。",
        ),
        "customer_profile": (
            "客户画像完整度",
            "客户关键资料存在缺口",
            "补齐学校、成绩层级、学习现状，以及邀约阶段的校区和距离信息。",
        ),
    }
    issue_category = {
        "no_followup": "followup_discipline",
        "missing_summary": "followup_discipline",
        "missing_next_action": "followup_discipline",
        "missing_next_followup": "followup_discipline",
        "missing_outcome": "outcome_management",
        "outcome_stage_mismatch": "outcome_management",
        "stale_stage": "pipeline_progress",
        "missing_profile": "customer_profile",
    }
    items: list[dict] = []

    def append_issue(
        consultant: User,
        category: str,
        category_label: str,
        title: str,
        detail: str,
        suggested_action: str,
        issue_count: int,
        severity: str,
        sample_customer_id=None,
        sample_customer_name=None,
    ) -> None:
        items.append(
            {
                "issue_id": f"{consultant.user_id}:{category}",
                "consultant_id": consultant.user_id,
                "consultant_name": consultant.name,
                "category": category,
                "category_label": category_label,
                "severity": severity,
                "issue_count": issue_count,
                "title": title,
                "detail": detail,
                "suggested_action": suggested_action,
                "sample_customer_id": sample_customer_id,
                "sample_customer_name": sample_customer_name,
                "task_title": f"【能力辅导】{category_label}改进",
                "task_description": f"当前发现 {issue_count} 项相关问题。{detail} 建议动作：{suggested_action}",
            }
        )

    for consultant in consultants:
        quality_report = analyze_data_quality(db=db, owner_id=consultant.user_id)
        grouped: dict[str, list[dict]] = {}
        for issue in quality_report["issues"]:
            category = issue_category.get(issue["issue_type"])
            if category:
                grouped.setdefault(category, []).append(issue)
        for category, category_issues in grouped.items():
            category_label, title, suggested_action = category_meta[category]
            sample = category_issues[0]
            high_count = sum(issue["severity"] == "high" for issue in category_issues)
            severity = "high" if high_count or len(category_issues) >= 3 else "medium"
            append_issue(
                consultant=consultant,
                category=category,
                category_label=category_label,
                title=title,
                detail=f"共 {len(category_issues)} 项，示例：{sample['customer_name']}，{sample['title']}。",
                suggested_action=suggested_action,
                issue_count=len(category_issues),
                severity=severity,
                sample_customer_id=sample["customer_id"],
                sample_customer_name=sample["customer_name"],
            )

        overdue_manual_tasks = list(
            db.scalars(
                select(ManualTask).where(
                    ManualTask.assigned_to == consultant.user_id,
                    ManualTask.status == ManualTaskStatus.PENDING,
                    ManualTask.due_at < now,
                )
            ).all()
        )
        if overdue_manual_tasks:
            sample_task = overdue_manual_tasks[0]
            append_issue(
                consultant=consultant,
                category="task_execution",
                category_label="任务执行",
                title="主管任务存在逾期",
                detail=f"当前有 {len(overdue_manual_tasks)} 项主管任务已过截止时间，示例：{sample_task.title}。",
                suggested_action="先确认逾期原因和新的完成时间，再要求提交明确执行结果。",
                issue_count=len(overdue_manual_tasks),
                severity="high",
                sample_customer_id=sample_task.customer_id,
            )

        task_center = build_task_center(db=db, current_user=consultant)
        if task_center.appointment_recovery_count:
            append_issue(
                consultant=consultant,
                category="appointment_recovery",
                category_label="邀约挽回",
                title="异常邀约仍待挽回",
                detail=f"当前有 {task_center.appointment_recovery_count} 个爽约、取消或改期任务尚未闭环。",
                suggested_action="逐个确认家长真实原因，重新安排时间或调整转化策略，并填写挽回结果。",
                issue_count=task_center.appointment_recovery_count,
                severity="high" if task_center.appointment_recovery_count >= 2 else "medium",
            )

        copied_count = int(
            db.scalar(
                select(func.count(KnowledgeUsageEvent.event_id)).where(
                    KnowledgeUsageEvent.recorded_by == consultant.user_id,
                    KnowledgeUsageEvent.event_type == KnowledgeUsageEventType.COPIED,
                )
            )
            or 0
        )
        adopted_count = int(
            db.scalar(
                select(func.count(KnowledgeUsageEvent.event_id)).where(
                    KnowledgeUsageEvent.recorded_by == consultant.user_id,
                    KnowledgeUsageEvent.event_type == KnowledgeUsageEventType.ADOPTED,
                )
            )
            or 0
        )
        if copied_count >= 3 and adopted_count / copied_count < 0.25:
            append_issue(
                consultant=consultant,
                category="knowledge_application",
                category_label="知识应用",
                title="知识复制后采纳偏少",
                detail=f"已复制知识 {copied_count} 次，记录采纳 {adopted_count} 次。",
                suggested_action="复盘推荐内容是否真正用于沟通，并在使用后及时记录采纳。",
                issue_count=copied_count - adopted_count,
                severity="medium",
            )

    severity_rank = {"high": 0, "medium": 1, "low": 2}
    items.sort(key=lambda item: (severity_rank.get(item["severity"], 9), -item["issue_count"], item["consultant_name"]))
    return {
        "total": len(items),
        "high_count": sum(item["severity"] == "high" for item in items),
        "affected_consultant_count": len({item["consultant_id"] for item in items}),
        "items": items,
    }

from datetime import date, datetime, time, timedelta, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from app.models.appointment import AppointmentStatus, AppointmentType, CustomerAppointment
from app.models.conversion import (
    ConversionOutcomeStatus,
    CustomerConversionOutcome,
    CustomerConversionOutcomeHistory,
)
from app.models.customer import Customer, CustomerStage
from app.models.followup import CustomerFollowup
from app.models.manual_task import ManualTask, ManualTaskStatus
from app.models.task_resolution import CustomerTaskResolution, TaskResolutionStatus
from app.models.user import User, UserRole
from app.core.workspace_context import WorkspaceActor
from app.schemas.task import (
    ManualTaskCreate,
    ManualTaskTrackingResponse,
    ManualTaskUpdate,
    TaskCenterResponse,
    TaskItemResponse,
    TaskResolutionResponse,
    TaskResolveRequest,
)
from app.services.customer_access_policy import CustomerAction, can_access_customer


TERMINAL_STAGES = {CustomerStage.WON, CustomerStage.PAUSED, CustomerStage.LOST}
RECOVERY_STATUSES = {
    AppointmentStatus.NO_SHOW,
    AppointmentStatus.CANCELLED,
    AppointmentStatus.RESCHEDULED,
}
EVIDENCE_REQUIRED_TASK_TYPES = {
    "first_touch",
    "overdue_followup",
    "today_followup",
    "schedule_trial",
    "plan_after_trial",
    "close_quote",
    "weekly_maintenance",
    "pause_reactivation",
    "lost_reactivation",
}


def _naive(value: datetime | None) -> datetime | None:
    if not value:
        return None
    return value.replace(tzinfo=None)


def appointment_recovery_task_id(appointment: CustomerAppointment) -> str:
    scheduled_at = appointment.scheduled_at
    if scheduled_at.tzinfo is None:
        scheduled_at = scheduled_at.replace(tzinfo=timezone.utc)
    event_version = int(scheduled_at.timestamp())
    return (
        f"appointment-recovery-{appointment.appointment_id}-"
        f"{appointment.status.value}-{event_version}"
    )


def _pause_resume_date(outcome: CustomerConversionOutcome | None) -> date | None:
    if not outcome or not outcome.pause_until:
        return None
    try:
        return date.fromisoformat(outcome.pause_until)
    except ValueError:
        return None


def _customer_task_base(customer: Customer) -> dict:
    return {
        "customer_id": customer.customer_id,
        "parent_name": customer.parent_name,
        "student_name": customer.student_name,
        "student_grade": customer.student_grade,
        "intent_subject": customer.intent_subject,
        "phone": customer.phone,
        "current_stage": customer.current_stage,
    }


def _manual_task_to_item(task: ManualTask, customer: Customer | None, now: datetime) -> TaskItemResponse:
    due_at = _naive(task.due_at)
    today = datetime.now(timezone.utc).date()
    start_of_day = datetime.combine(today, time.min)
    if customer:
        base = _customer_task_base(customer)
    else:
        base = {
            "customer_id": None,
            "parent_name": "杂项任务",
            "student_name": None,
            "student_grade": "",
            "intent_subject": "",
            "phone": "无绑定客户",
            "current_stage": None,
        }
    return TaskItemResponse(
        task_id=f"manual-{task.task_id}",
        task_type="manual_task",
        priority=task.priority.value,
        title=task.title,
        reason=task.description or "手动记录的待办事项。",
        suggested_action=task.description or "按约定时间完成该事项。",
        due_at=task.due_at,
        source_id=task.task_id,
        source_type="manual_task",
        assigned_to=task.assigned_to,
        created_by=task.created_by,
        is_overdue=due_at is not None and due_at < start_of_day and task.deferred_until is None,
        **base,
    )


STAGE_TASK_STAGES = {
    CustomerStage.CONTACTED_WAIT_TRIAL,
    CustomerStage.VISITED_WAIT_TRIAL,
    CustomerStage.TRIAL_WAIT_PLAN,
    CustomerStage.QUOTED_WAIT_CLOSE,
}


def _append_stage_tasks(
    items: list[TaskItemResponse],
    customer: Customer,
    active_appointment_types: set[AppointmentType],
) -> bool:
    base = _customer_task_base(customer)
    if customer.current_stage in {CustomerStage.CONTACTED_WAIT_TRIAL, CustomerStage.VISITED_WAIT_TRIAL}:
        if AppointmentType.TRIAL in active_appointment_types:
            return False
        direct_to_trial = customer.current_stage == CustomerStage.CONTACTED_WAIT_TRIAL
        items.append(
            TaskItemResponse(
                task_id=f"stage-trial-{customer.customer_id}",
                task_type="schedule_trial",
                priority="medium",
                title="已沟通待安排试听" if direct_to_trial else "到访后待安排试听",
                reason=(
                    "客户已同意直接试听或测评，但还没有形成正式邀约。"
                    if direct_to_trial
                    else "客户已经到访，但还没有形成正式试听或测评邀约。"
                ),
                suggested_action=(
                    "进入跟进页，确认试听或测评时间并保存正式邀约。"
                    if direct_to_trial
                    else "进入跟进页，补充到访反馈并确认试听或测评时间。"
                ),
                source_type="customer_stage",
                **base,
            )
        )
        return True
    if customer.current_stage == CustomerStage.TRIAL_WAIT_PLAN:
        items.append(
            TaskItemResponse(
                task_id=f"stage-plan-{customer.customer_id}",
                task_type="plan_after_trial",
                priority="medium",
                title="试听后待出方案",
                reason="客户已经完成试听或测评，需要尽快输出学习方案，避免热度下降。",
                suggested_action="进入跟进页，补充试听反馈，约定方案沟通时间。",
                source_type="customer_stage",
                **base,
            )
        )
        return True
    if customer.current_stage == CustomerStage.QUOTED_WAIT_CLOSE:
        items.append(
            TaskItemResponse(
                task_id=f"stage-close-{customer.customer_id}",
                task_type="close_quote",
                priority="high",
                title="报价后待成交",
                reason="客户已到报价/成交前阶段，需要确认决策人、预算和最后顾虑。",
                suggested_action="进入跟进页，记录家长顾虑并推进报名确认。",
                source_type="customer_stage",
                **base,
            )
        )
        return True
    return False


def _is_resolution_active(resolution: CustomerTaskResolution, now: datetime) -> bool:
    if resolution.status == TaskResolutionStatus.RESOLVED:
        return True
    if resolution.status == TaskResolutionStatus.DEFERRED:
        resume_at = _naive(resolution.resume_at)
        return resume_at is not None and resume_at > _naive(now)
    return False


def _filter_resolved_tasks(
    db: Session,
    items: list[TaskItemResponse],
    current_user: User,
    now: datetime,
) -> list[TaskItemResponse]:
    if not items:
        return items
    task_ids = [item.task_id for item in items]
    rows = db.scalars(
        select(CustomerTaskResolution).where(
            CustomerTaskResolution.task_id.in_(task_ids),
            CustomerTaskResolution.resolved_by == current_user.user_id,
        )
    ).all()
    active_task_ids = {
        row.task_id
        for row in rows
        if _is_resolution_active(row, now)
    }
    return [item for item in items if item.task_id not in active_task_ids]


def _visible_manual_task_stmt(current_user: User):
    stmt = select(ManualTask).where(ManualTask.status.in_([ManualTaskStatus.PENDING, ManualTaskStatus.DEFERRED]))
    if current_user.role == UserRole.CONSULTANT:
        stmt = stmt.where(ManualTask.assigned_to == current_user.user_id)
    return stmt


def _can_manage_manual_task(current_user: User, task: ManualTask) -> bool:
    if current_user.role in {UserRole.PRINCIPAL, UserRole.CONSULTANT_MANAGER, UserRole.ADMIN}:
        return True
    return task.assigned_to == current_user.user_id or task.created_by == current_user.user_id


def _recover_disappeared_task(
    db: Session,
    current_user: User,
    task_id: str,
) -> tuple[str, UUID, UUID | None] | None:
    customer_prefixes = {
        "first-touch-": "first_touch",
        "stage-trial-": "schedule_trial",
        "stage-plan-": "plan_after_trial",
        "stage-close-": "close_quote",
    }
    if task_id.startswith("weekly-maintenance-"):
        raw_customer_id = task_id.removeprefix("weekly-maintenance-")[:36]
        try:
            customer_id = UUID(raw_customer_id)
        except ValueError:
            return None
        customer = db.get(Customer, customer_id)
        if not customer or customer.is_deleted or customer.current_stage != CustomerStage.WON:
            return None
        if current_user.role == UserRole.CONSULTANT and customer.owner_id != current_user.user_id:
            return None
        return "weekly_maintenance", customer_id, None
    if task_id.startswith("pause-reactivation-"):
        raw_customer_id = task_id.removeprefix("pause-reactivation-")[:36]
        try:
            customer_id = UUID(raw_customer_id)
        except ValueError:
            return None
        customer = db.get(Customer, customer_id)
        if not customer or customer.is_deleted:
            return None
        if current_user.role == UserRole.CONSULTANT and customer.owner_id != current_user.user_id:
            return None
        return "pause_reactivation", customer_id, None
    if task_id.startswith("lost-reactivation-"):
        try:
            history_id = UUID(task_id.removeprefix("lost-reactivation-"))
        except ValueError:
            return None
        history = db.get(CustomerConversionOutcomeHistory, history_id)
        if not history:
            return None
        customer = db.get(Customer, history.customer_id)
        if not customer or customer.is_deleted:
            return None
        if current_user.role == UserRole.CONSULTANT and customer.owner_id != current_user.user_id:
            return None
        return "lost_reactivation", customer.customer_id, history.history_id
    for prefix, task_type in customer_prefixes.items():
        if task_id.startswith(prefix):
            try:
                customer_id = UUID(task_id.removeprefix(prefix))
            except ValueError:
                return None
            customer = db.get(Customer, customer_id)
            if not customer or customer.is_deleted:
                return None
            if current_user.role == UserRole.CONSULTANT and customer.owner_id != current_user.user_id:
                return None
            return task_type, customer_id, None

    followup_prefixes = {
        "overdue-followup-": "overdue_followup",
        "today-followup-": "today_followup",
    }
    for prefix, task_type in followup_prefixes.items():
        if task_id.startswith(prefix):
            try:
                followup_id = UUID(task_id.removeprefix(prefix))
            except ValueError:
                return None
            followup = db.get(CustomerFollowup, followup_id)
            if not followup:
                return None
            if current_user.role == UserRole.CONSULTANT and followup.consultant_id != current_user.user_id:
                return None
            return task_type, followup.customer_id, followup.followup_id

    if task_id.startswith("appointment-recovery-"):
        try:
            appointment_id = UUID(task_id.removeprefix("appointment-recovery-")[:36])
        except ValueError:
            return None
        appointment = db.get(CustomerAppointment, appointment_id)
        if not appointment:
            return None
        if current_user.role == UserRole.CONSULTANT and appointment.consultant_id != current_user.user_id:
            return None
        return "appointment_recovery", appointment.customer_id, appointment.appointment_id
    return None


def build_task_center(db: Session, current_user: User, include_resolved: bool = False) -> TaskCenterResponse:
    now = datetime.now(timezone.utc)
    today = datetime.now(timezone.utc).date()
    start_of_day = datetime.combine(today, time.min)
    end_of_day = datetime.combine(today, time.max)

    customer_stmt = select(Customer).where(
        Customer.is_deleted.is_(False),
        Customer.current_stage != CustomerStage.LOST,
    )
    if current_user.role == UserRole.CONSULTANT:
        customer_stmt = customer_stmt.where(Customer.owner_id == current_user.user_id)
    customers = list(db.scalars(customer_stmt).all())
    customers_by_id = {customer.customer_id: customer for customer in customers}
    customer_ids = list(customers_by_id)
    outcomes_by_customer = {
        outcome.customer_id: outcome
        for outcome in db.scalars(
            select(CustomerConversionOutcome).where(
                CustomerConversionOutcome.customer_id.in_(customer_ids),
            )
        ).all()
    } if customer_ids else {}
    latest_reactivations: dict[UUID, CustomerConversionOutcomeHistory] = {}
    if customer_ids:
        for history in db.scalars(
            select(CustomerConversionOutcomeHistory)
            .where(CustomerConversionOutcomeHistory.customer_id.in_(customer_ids))
            .order_by(
                CustomerConversionOutcomeHistory.customer_id,
                CustomerConversionOutcomeHistory.reactivated_at.desc(),
            )
        ).all():
            latest_reactivations.setdefault(history.customer_id, history)

    followup_stmt = select(CustomerFollowup).order_by(
        CustomerFollowup.customer_id,
        CustomerFollowup.followup_time.desc(),
    )
    followup_stmt = followup_stmt.where(CustomerFollowup.customer_id.in_(customer_ids))
    latest_followups: dict[UUID, CustomerFollowup] = {}
    latest_valid_followups: dict[UUID, CustomerFollowup] = {}
    latest_maintenance_followups: dict[UUID, CustomerFollowup] = {}
    for followup in db.scalars(followup_stmt).all():
        if followup.customer_id in customers_by_id:
            latest_followups.setdefault(followup.customer_id, followup)
            if followup.is_valid_contact:
                latest_valid_followups.setdefault(followup.customer_id, followup)
            if followup.is_valid_contact and followup.stage_at_followup == CustomerStage.WON:
                latest_maintenance_followups.setdefault(followup.customer_id, followup)

    appointment_stmt = select(CustomerAppointment)
    appointment_stmt = appointment_stmt.where(CustomerAppointment.customer_id.in_(customer_ids))
    appointments = list(db.scalars(appointment_stmt.order_by(CustomerAppointment.scheduled_at.desc())).all())
    formal_followup_ids = {
        appointment.source_followup_id
        for appointment in appointments
        if appointment.source_followup_id is not None
    }
    active_appointment_types_by_customer: dict[UUID, set[AppointmentType]] = {}
    for appointment in appointments:
        if appointment.status in {AppointmentStatus.SCHEDULED, AppointmentStatus.RESCHEDULED}:
            active_appointment_types_by_customer.setdefault(appointment.customer_id, set()).add(
                appointment.appointment_type
            )
    recovery_appointments = [item for item in appointments if item.status in RECOVERY_STATUSES]
    recovery_task_ids = [appointment_recovery_task_id(item) for item in recovery_appointments]
    active_recovery_task_ids: set[str] = set()
    if recovery_task_ids:
        recovery_resolutions = db.scalars(
            select(CustomerTaskResolution).where(
                CustomerTaskResolution.task_id.in_(recovery_task_ids),
                CustomerTaskResolution.resolved_by == current_user.user_id,
            )
        ).all()
        active_recovery_task_ids = {
            resolution.task_id
            for resolution in recovery_resolutions
            if _is_resolution_active(resolution, now)
        }
    pending_recovery_appointments = [
        appointment
        for appointment in recovery_appointments
        if appointment_recovery_task_id(appointment) not in active_recovery_task_ids
    ]
    recovery_customer_ids = {item.customer_id for item in pending_recovery_appointments}

    items: list[TaskItemResponse] = []
    for customer in customers:
        base = _customer_task_base(customer)
        latest = latest_followups.get(customer.customer_id)
        if customer.current_stage == CustomerStage.PAUSED:
            resume_date = _pause_resume_date(outcomes_by_customer.get(customer.customer_id))
            if resume_date is not None and resume_date > today:
                continue
            due_date = resume_date or today
            due_at = datetime.combine(due_date, time(hour=9))
            resume_key = resume_date.isoformat() if resume_date else "unscheduled"
            items.append(
                TaskItemResponse(
                    task_id=f"pause-reactivation-{customer.customer_id}-{resume_key}",
                    task_type="pause_reactivation",
                    priority="high" if resume_date is None or resume_date < today else "medium",
                    title="暂缓客户待恢复跟进",
                    reason=(
                        "暂缓记录缺少有效恢复日期，需要核对后重新联系。"
                        if resume_date is None
                        else f"约定的恢复日期是 {resume_date.isoformat()}，现在可以重新联系家长。"
                    ),
                    suggested_action="进入跟进页，确认当前需求；有效沟通后选择恢复到的业务阶段。",
                    due_at=due_at,
                    source_type="conversion_outcome",
                    is_overdue=resume_date is None or due_date < today,
                    **base,
                )
            )
            continue
        if customer.current_stage == CustomerStage.WON:
            week_start = start_of_day - timedelta(days=start_of_day.weekday())
            latest_maintenance = latest_maintenance_followups.get(customer.customer_id)
            latest_maintenance_time = _naive(latest_maintenance.followup_time) if latest_maintenance else None
            if latest_maintenance_time is None or latest_maintenance_time < week_start:
                outcome = outcomes_by_customer.get(customer.customer_id)
                first_due_at = (
                    _naive(outcome.updated_at or outcome.created_at) + timedelta(days=7)
                    if outcome and latest_maintenance_time is None
                    else None
                )
                due_at = first_due_at or (week_start + timedelta(days=4, hours=18))
                iso_year, iso_week, _ = today.isocalendar()
                items.append(
                    TaskItemResponse(
                        task_id=f"weekly-maintenance-{customer.customer_id}-{iso_year}-W{iso_week:02d}",
                        task_type="weekly_maintenance",
                        priority="medium",
                        title="成交客户首次维护" if latest_maintenance_time is None else "成交客户本周维护",
                        reason=(
                            "客户已经成交，需要在成交后一周内完成首次维护并确认服务衔接。"
                            if latest_maintenance_time is None
                            else "成交客户本周还没有维护记录，可了解学习反馈并发现其他科目需求。"
                        ),
                        suggested_action="联系家长，记录本周学习反馈、服务问题和其他科目需求。",
                        due_at=due_at,
                        source_type="customer",
                        is_overdue=due_at < _naive(now),
                        **base,
                    )
                )
            continue
        reactivation = latest_reactivations.get(customer.customer_id)
        latest_valid = latest_valid_followups.get(customer.customer_id)
        if reactivation and (
            not latest_valid
            or _naive(latest_valid.followup_time) <= _naive(reactivation.reactivated_at)
        ):
            due_at = _naive(reactivation.reactivated_at) + timedelta(days=1)
            items.append(
                TaskItemResponse(
                    task_id=f"lost-reactivation-{reactivation.history_id}",
                    task_type="lost_reactivation",
                    priority="high" if due_at < _naive(now) else "medium",
                    title="重新激活客户待跟进",
                    reason="该客户已从历史流失状态重新打开，需要在 24 小时内确认当前需求和下一步。",
                    suggested_action="进入跟进页完成有效沟通；未接通不会关闭本任务。",
                    due_at=due_at,
                    source_id=reactivation.history_id,
                    source_type="conversion_outcome_history",
                    is_overdue=due_at < _naive(now),
                    **base,
                )
            )
            continue
        if customer.customer_id in recovery_customer_ids:
            continue
        has_stage_task = _append_stage_tasks(
            items,
            customer,
            active_appointment_types_by_customer.get(customer.customer_id, set()),
        )
        if has_stage_task or customer.current_stage in STAGE_TASK_STAGES:
            continue
        if not latest:
            items.append(
                TaskItemResponse(
                    task_id=f"first-touch-{customer.customer_id}",
                    task_type="first_touch",
                    priority="medium",
                    title="新客户待首次联系",
                    reason="客户还没有跟进记录，需要先完成首次联系尝试；接通后确认需求、年级科目和到访可能性。",
                    suggested_action="进入跟进页，完成首次沟通记录。",
                    source_type="customer",
                    **base,
                )
            )
            continue

        if latest.followup_id in formal_followup_ids:
            continue

        due_at = _naive(latest.next_followup_at)
        if due_at and due_at < start_of_day:
            items.append(
                TaskItemResponse(
                    task_id=f"overdue-followup-{latest.followup_id}",
                    task_type="overdue_followup",
                    priority="high",
                    title="超期未跟进",
                    reason=f"原计划跟进时间是 {due_at.strftime('%Y-%m-%d %H:%M')}，现在已经超期。",
                    suggested_action="优先联系家长，并更新下一步动作。",
                    due_at=latest.next_followup_at,
                    source_id=latest.followup_id,
                    source_type="followup",
                    is_overdue=True,
                    **base,
                )
            )
        elif due_at and due_at <= end_of_day:
            items.append(
                TaskItemResponse(
                    task_id=f"today-followup-{latest.followup_id}",
                    task_type="today_followup",
                    priority="medium",
                    title="今日应跟进",
                    reason=f"计划今天 {due_at.strftime('%H:%M')} 跟进。",
                    suggested_action=latest.next_action,
                    due_at=latest.next_followup_at,
                    source_id=latest.followup_id,
                    source_type="followup",
                    **base,
                )
            )

    for appointment in pending_recovery_appointments:
        customer = customers_by_id.get(appointment.customer_id)
        if not customer or customer.current_stage in TERMINAL_STAGES:
            continue
        base = _customer_task_base(customer)
        status_label = {
            AppointmentStatus.NO_SHOW: "爽约",
            AppointmentStatus.CANCELLED: "取消",
            AppointmentStatus.RESCHEDULED: "改期",
        }.get(appointment.status, "邀约变动")
        items.append(
            TaskItemResponse(
                task_id=appointment_recovery_task_id(appointment),
                task_type="appointment_recovery",
                priority="high" if appointment.status in {AppointmentStatus.NO_SHOW, AppointmentStatus.CANCELLED} else "medium",
                title=f"{status_label}后待跟进",
                reason="该客户的邀约没有按原计划完成，需要尽快确认原因和下一次安排。",
                suggested_action="进入跟进页，记录真实原因，并重新约定时间或调整转化策略。",
                due_at=appointment.scheduled_at,
                source_id=appointment.appointment_id,
                source_type="appointment",
                is_overdue=_naive(appointment.scheduled_at) is not None and _naive(appointment.scheduled_at) < start_of_day,
                **base,
            )
        )

    manual_stmt = _visible_manual_task_stmt(current_user).order_by(ManualTask.due_at.asc())
    manual_tasks = db.scalars(manual_stmt).all()
    manual_customer_ids = [task.customer_id for task in manual_tasks if task.customer_id]
    manual_customers = {
        customer.customer_id: customer
        for customer in db.scalars(select(Customer).where(Customer.customer_id.in_(manual_customer_ids))).all()
    } if manual_customer_ids else {}
    for manual_task in manual_tasks:
        if manual_task.status == ManualTaskStatus.DEFERRED:
            deferred_until = _naive(manual_task.deferred_until)
            if deferred_until is not None and deferred_until > _naive(now):
                continue
        customer = manual_customers.get(manual_task.customer_id)
        items.append(_manual_task_to_item(manual_task, customer, now))

    priority_rank = {"high": 0, "medium": 1, "low": 2}
    if not include_resolved:
        items = _filter_resolved_tasks(db=db, items=items, current_user=current_user, now=now)
    items.sort(key=lambda item: (priority_rank.get(item.priority, 9), _naive(item.due_at) or datetime.max))
    return TaskCenterResponse(
        total=len(items),
        high_count=sum(1 for item in items if item.priority == "high"),
        overdue_count=sum(1 for item in items if item.is_overdue),
        appointment_recovery_count=sum(1 for item in items if item.task_type == "appointment_recovery"),
        close_action_count=sum(1 for item in items if item.task_type in {"plan_after_trial", "close_quote"}),
        items=items if include_resolved else items[:80],
    )


def resolve_task(
    db: Session,
    current_user: WorkspaceActor,
    task_id: str,
    payload: TaskResolveRequest,
) -> CustomerTaskResolution | ManualTask | None:
    task = next(
        (item for item in build_task_center(db=db, current_user=current_user, include_resolved=True).items if item.task_id == task_id),
        None,
    )
    if task and task_id.startswith("manual-") and task.source_id:
        manual_task = db.get(ManualTask, task.source_id)
        if not manual_task or not _can_manage_manual_task(current_user, manual_task):
            return None
        if payload.status == TaskResolutionStatus.RESOLVED and not (payload.notes or "").strip():
            raise ValueError("完成主管下发任务时请填写执行结果。")
        manual_task.notes = payload.notes
        if payload.status == TaskResolutionStatus.RESOLVED:
            manual_task.status = ManualTaskStatus.RESOLVED
            manual_task.completed_at = datetime.now(timezone.utc)
            manual_task.completed_by = current_user.user_id
            manual_task.deferred_until = None
        else:
            manual_task.status = ManualTaskStatus.DEFERRED
            manual_task.deferred_until = payload.resume_at
        db.add(manual_task)
        db.commit()
        db.refresh(manual_task)
        return manual_task
    if task and task.customer_id:
        customer = db.get(Customer, task.customer_id)
        if (
            not customer
            or not can_access_customer(
                current_user,
                customer,
                CustomerAction.EDIT,
            )
        ):
            return None

    task_type = task.task_type if task else None
    if not task_type and task_id.startswith("appointment-recovery-"):
        task_type = "appointment_recovery"
    if (
        task
        and task_type in EVIDENCE_REQUIRED_TASK_TYPES
        and payload.status == TaskResolutionStatus.RESOLVED
    ):
        action_hint = {
            "schedule_trial": "请先进入跟进页保存正式试听安排，任务会在邀约建立后自动完成。",
            "plan_after_trial": "请先保存方案沟通记录并推进客户阶段，任务会自动完成。",
            "close_quote": "请先在客户详情登记成交、流失或暂缓结果，不能直接关闭成交推进任务。",
            "weekly_maintenance": "请先保存本周客户维护跟进，不能只填写备注完成维护任务。",
            "pause_reactivation": "请先完成一次有效跟进并恢复客户阶段，不能直接关闭暂缓恢复任务。",
            "lost_reactivation": "请先完成一次有效跟进，不能直接关闭重新激活任务。",
        }.get(task_type, "请先保存对应客户跟进，任务会在业务记录生效后自动完成。")
        raise ValueError(action_hint)
    if (
        task_type == "appointment_recovery"
        and payload.status == TaskResolutionStatus.RESOLVED
        and not (payload.notes or "").strip()
    ):
        raise ValueError("完成邀约挽回时请填写处理结果。")

    resolution = db.scalar(
        select(CustomerTaskResolution).where(
            CustomerTaskResolution.task_id == task_id,
            CustomerTaskResolution.resolved_by == current_user.user_id,
        )
    )
    if not task and not resolution:
        recovered = _recover_disappeared_task(db=db, current_user=current_user, task_id=task_id)
        if not recovered:
            return None
        task_type, customer_id, source_id = recovered
        customer = db.get(Customer, customer_id)
        if (
            not customer
            or not can_access_customer(
                current_user,
                customer,
                CustomerAction.EDIT,
            )
        ):
            return None
        resolution = CustomerTaskResolution(
            task_id=task_id,
            task_type=task_type,
            customer_id=customer_id,
            source_id=source_id,
            resolved_by=current_user.user_id,
            status=payload.status,
        )
    if not resolution:
        assert task is not None
        resolution = CustomerTaskResolution(
            task_id=task.task_id,
            task_type=task.task_type,
            customer_id=task.customer_id,
            source_id=task.source_id,
            resolved_by=current_user.user_id,
            status=payload.status,
        )
    resolution.status = payload.status
    resolution.notes = payload.notes
    resolution.resume_at = payload.resume_at if payload.status == TaskResolutionStatus.DEFERRED else None
    db.add(resolution)
    db.commit()
    db.refresh(resolution)
    return resolution


def create_manual_task(db: Session, current_user: User, payload: ManualTaskCreate) -> ManualTask:
    assigned_to = payload.assigned_to or current_user.user_id
    if assigned_to != current_user.user_id and current_user.role not in {UserRole.PRINCIPAL, UserRole.CONSULTANT_MANAGER, UserRole.ADMIN}:
        raise PermissionError("仅主管、校长或管理员可以给他人下发任务。")
    task = ManualTask(
        title=payload.title.strip(),
        description=payload.description.strip() if payload.description else None,
        priority=payload.priority,
        due_at=payload.due_at,
        assigned_to=assigned_to,
        created_by=current_user.user_id,
        customer_id=payload.customer_id,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


def update_manual_task(db: Session, current_user: User, task_id: UUID, payload: ManualTaskUpdate) -> ManualTask | None:
    task = db.get(ManualTask, task_id)
    if not task or not _can_manage_manual_task(current_user, task):
        return None
    if payload.assigned_to and payload.assigned_to != task.assigned_to:
        if current_user.role not in {UserRole.PRINCIPAL, UserRole.CONSULTANT_MANAGER, UserRole.ADMIN}:
            raise PermissionError("仅主管、校长或管理员可以改派任务。")
        task.assigned_to = payload.assigned_to
    for field in ["title", "description", "priority", "status", "due_at", "customer_id", "notes"]:
        value = getattr(payload, field)
        if value is not None:
            setattr(task, field, value.strip() if isinstance(value, str) else value)
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


def list_manual_task_tracking(
    db: Session,
    assigned_to: UUID | None = None,
    status_filter: ManualTaskStatus | None = None,
    limit: int = 100,
) -> ManualTaskTrackingResponse:
    assignee = aliased(User)
    creator = aliased(User)
    stmt = (
        select(ManualTask, assignee, creator, Customer)
        .join(assignee, assignee.user_id == ManualTask.assigned_to)
        .join(creator, creator.user_id == ManualTask.created_by)
        .outerjoin(Customer, Customer.customer_id == ManualTask.customer_id)
        .order_by(ManualTask.updated_at.desc(), ManualTask.due_at.desc())
    )
    if assigned_to:
        stmt = stmt.where(ManualTask.assigned_to == assigned_to)
    if status_filter:
        stmt = stmt.where(ManualTask.status == status_filter)
    rows = db.execute(stmt.limit(limit)).all()
    now = datetime.now(timezone.utc)
    items = []
    for task, assigned_user, creator_user, customer in rows:
        is_overdue = (
            task.status == ManualTaskStatus.PENDING
            and _naive(task.due_at) is not None
            and _naive(task.due_at) < _naive(now)
        )
        tracking_status = "overdue" if is_overdue else task.status.value
        items.append(
            {
                "task_id": task.task_id,
                "title": task.title,
                "description": task.description,
                "priority": task.priority,
                "status": task.status,
                "tracking_status": tracking_status,
                "due_at": task.due_at,
                "assigned_to": task.assigned_to,
                "assignee_name": assigned_user.name,
                "created_by": task.created_by,
                "creator_name": creator_user.name,
                "customer_id": task.customer_id,
                "parent_name": customer.parent_name if customer else None,
                "student_name": customer.student_name if customer else None,
                "student_grade": customer.student_grade if customer else None,
                "intent_subject": customer.intent_subject if customer else None,
                "completed_at": task.completed_at,
                "deferred_until": task.deferred_until,
                "notes": task.notes,
                "is_overdue": is_overdue,
                "created_at": task.created_at,
                "updated_at": task.updated_at,
            }
        )
    rank = {"overdue": 0, "pending": 1, "deferred": 2, "resolved": 3, "cancelled": 4}
    items.sort(key=lambda item: (rank.get(item["tracking_status"], 9), _naive(item["due_at"]) or datetime.max))
    return ManualTaskTrackingResponse(
        total=len(items),
        pending=sum(item["tracking_status"] == "pending" for item in items),
        overdue=sum(item["tracking_status"] == "overdue" for item in items),
        deferred=sum(item["tracking_status"] == "deferred" for item in items),
        resolved=sum(item["tracking_status"] == "resolved" for item in items),
        cancelled=sum(item["tracking_status"] == "cancelled" for item in items),
        items=items,
    )


def list_task_resolutions(
    db: Session,
    current_user: User,
    limit: int = 20,
) -> list[TaskResolutionResponse]:
    stmt = (
        select(CustomerTaskResolution, Customer, User)
        .join(Customer, Customer.customer_id == CustomerTaskResolution.customer_id)
        .join(User, User.user_id == CustomerTaskResolution.resolved_by)
        .order_by(CustomerTaskResolution.updated_at.desc())
        .limit(limit)
    )
    if current_user.role == UserRole.CONSULTANT:
        stmt = stmt.where(CustomerTaskResolution.resolved_by == current_user.user_id)
    rows = db.execute(stmt).all()
    return [
        TaskResolutionResponse(
            resolution_id=resolution.resolution_id,
            task_id=resolution.task_id,
            task_type=resolution.task_type,
            status=resolution.status,
            notes=resolution.notes,
            resume_at=resolution.resume_at,
            resolved_by=resolution.resolved_by,
            resolver_name=user.name,
            customer_id=customer.customer_id,
            parent_name=customer.parent_name,
            student_grade=customer.student_grade,
            intent_subject=customer.intent_subject,
            created_at=resolution.updated_at or resolution.created_at,
        )
        for resolution, customer, user in rows
    ]

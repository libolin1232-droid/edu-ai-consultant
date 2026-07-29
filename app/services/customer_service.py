from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.appointment import AppointmentStatus, CustomerAppointment
from app.models.customer import Customer, CustomerOwnerTransfer, CustomerStage, CustomerStageLog
from app.models.manual_task import ManualTask, ManualTaskStatus
from app.models.user import User
from app.schemas.customer import CustomerCreate, CustomerUpdate
from app.services.system_service import add_audit_log
from app.services.feishu_calendar_service import queue_appointment_calendar_sync


@dataclass(frozen=True)
class CustomerPoolMoveResult:
    transfer: CustomerOwnerTransfer
    pending_tasks_moved: int
    active_appointments_moved: int


def create_customer(
    db: Session,
    payload: CustomerCreate,
    *,
    workspace_id: UUID,
    owner_id: UUID,
    pool_manager_id: UUID | None = None,
) -> Customer:
    if pool_manager_id is not None and owner_id != pool_manager_id:
        raise ValueError("资源池客户必须由对应主管负责。")
    customer = Customer(
        workspace_id=workspace_id,
        parent_name=payload.parent_name,
        student_name=payload.student_name,
        student_grade=payload.student_grade,
        intent_subject=payload.intent_subject,
        target_course_type=payload.target_course_type,
        lead_source=payload.lead_source,
        phone=payload.phone,
        wechat_id=payload.wechat_id,
        campus_name=payload.campus_name,
        distance_km=payload.distance_km,
        current_school=payload.current_school,
        current_score_level=payload.current_score_level,
        current_learning_status=payload.current_learning_status,
        has_previous_tutoring=payload.has_previous_tutoring,
        is_learning_elsewhere=payload.is_learning_elsewhere,
        owner_id=owner_id,
        pool_manager_id=pool_manager_id,
    )
    db.add(customer)
    db.commit()
    db.refresh(customer)
    return customer


def update_customer(db: Session, customer: Customer, payload: CustomerUpdate) -> Customer:
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(customer, field, value)
    db.add(customer)
    db.commit()
    db.refresh(customer)
    return customer


def transition_customer_stage(
    db: Session,
    customer: Customer,
    to_stage: CustomerStage,
    changed_by: UUID,
    reason: str | None,
) -> Customer:
    stage_log = CustomerStageLog(
        customer_id=customer.customer_id,
        from_stage=customer.current_stage,
        to_stage=to_stage,
        changed_by=changed_by,
        reason=reason,
        created_at=datetime.now(timezone.utc),
    )
    customer.current_stage = to_stage
    db.add(stage_log)
    db.add(customer)
    db.commit()
    db.refresh(customer)
    return customer


def transfer_customer_owner(
    db: Session,
    customer: Customer,
    to_owner: User,
    changed_by: UUID,
    reason: str,
    *,
    commit: bool = True,
) -> CustomerOwnerTransfer:
    if customer.owner_id == to_owner.user_id:
        raise ValueError("新负责人不能与当前负责人相同。")
    reason = reason.strip()
    if len(reason) < 2:
        raise ValueError("请填写客户转交原因。")

    previous_owner_id = customer.owner_id
    transfer = CustomerOwnerTransfer(
        customer_id=customer.customer_id,
        from_owner_id=previous_owner_id,
        to_owner_id=to_owner.user_id,
        changed_by=changed_by,
        reason=reason,
    )
    active_appointments = db.scalars(
        select(CustomerAppointment).where(
            CustomerAppointment.customer_id == customer.customer_id,
            CustomerAppointment.status.in_([AppointmentStatus.SCHEDULED, AppointmentStatus.RESCHEDULED]),
        )
    ).all()
    for appointment in active_appointments:
        appointment.consultant_id = to_owner.user_id
        db.add(appointment)
        queue_appointment_calendar_sync(db, appointment)

    pending_tasks = db.scalars(
        select(ManualTask).where(
            ManualTask.customer_id == customer.customer_id,
            ManualTask.status.in_([ManualTaskStatus.PENDING, ManualTaskStatus.DEFERRED]),
        )
    ).all()
    for task in pending_tasks:
        task.assigned_to = to_owner.user_id
        db.add(task)

    customer.owner_id = to_owner.user_id
    customer.pool_manager_id = None
    db.add(customer)
    db.add(transfer)
    db.flush()
    add_audit_log(
        db,
        action="customer.transfer_owner",
        entity_type="customer",
        entity_id=customer.customer_id,
        actor_id=changed_by,
        summary="转交客户负责人",
        details={
            "from_owner_id": str(previous_owner_id),
            "to_owner_id": str(to_owner.user_id),
            "active_appointments_moved": len(active_appointments),
            "pending_tasks_moved": len(pending_tasks),
        },
    )
    if commit:
        db.commit()
        db.refresh(transfer)
    return transfer


def move_customer_to_manager_pool(
    db: Session,
    *,
    customer: Customer,
    manager_id: UUID,
    changed_by: UUID,
    reason: str,
) -> CustomerPoolMoveResult:
    previous_owner_id = customer.owner_id
    active_appointments = db.scalars(
        select(CustomerAppointment).where(
            CustomerAppointment.customer_id == customer.customer_id,
            CustomerAppointment.status.in_(
                [AppointmentStatus.SCHEDULED, AppointmentStatus.RESCHEDULED]
            ),
        )
    ).all()
    for appointment in active_appointments:
        appointment.consultant_id = manager_id
        db.add(appointment)
        queue_appointment_calendar_sync(db, appointment)

    pending_tasks = db.scalars(
        select(ManualTask).where(
            ManualTask.customer_id == customer.customer_id,
            ManualTask.status.in_([ManualTaskStatus.PENDING, ManualTaskStatus.DEFERRED]),
        )
    ).all()
    for task in pending_tasks:
        task.assigned_to = manager_id
        db.add(task)

    customer.owner_id = manager_id
    customer.pool_manager_id = manager_id
    transfer = CustomerOwnerTransfer(
        customer_id=customer.customer_id,
        from_owner_id=previous_owner_id,
        to_owner_id=manager_id,
        changed_by=changed_by,
        reason=reason.strip(),
    )
    db.add(customer)
    db.add(transfer)
    db.flush()
    add_audit_log(
        db,
        action="customer.move_to_manager_pool",
        entity_type="customer",
        entity_id=customer.customer_id,
        actor_id=changed_by,
        summary="离职客户自动进入直属主管资源池",
        details={
            "from_owner_id": str(previous_owner_id),
            "pool_manager_id": str(manager_id),
            "active_appointments_moved": len(active_appointments),
            "pending_tasks_moved": len(pending_tasks),
        },
    )
    return CustomerPoolMoveResult(
        transfer=transfer,
        pending_tasks_moved=len(pending_tasks),
        active_appointments_moved=len(active_appointments),
    )

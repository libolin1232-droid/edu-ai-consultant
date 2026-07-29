from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.appointment import (
    AppointmentStatus,
    AppointmentType,
    CustomerAppointment,
    CustomerAppointmentChange,
)
from app.models.customer import Customer, CustomerStage, CustomerStageLog
from app.models.followup import CustomerFollowup
from app.schemas.appointment import AppointmentCreate, AppointmentUpdate
from app.services.feishu_calendar_service import queue_appointment_calendar_sync


ACTIVE_STAGE_RANK = {
    CustomerStage.NEW_LEAD: 0,
    CustomerStage.FIRST_CONTACT: 1,
    CustomerStage.CONTACTED_WAIT_INVITE: 2,
    CustomerStage.CONTACTED_WAIT_TRIAL: 3,
    CustomerStage.INVITED_WAIT_VISIT: 3,
    CustomerStage.VISITED_WAIT_TRIAL: 4,
    CustomerStage.TRIAL_WAIT_PLAN: 5,
    CustomerStage.QUOTED_WAIT_CLOSE: 6,
}


def create_appointment(db: Session, payload: AppointmentCreate, consultant_id: UUID) -> CustomerAppointment:
    appointment = CustomerAppointment(
        customer_id=payload.customer_id,
        consultant_id=consultant_id,
        source_followup_id=payload.source_followup_id,
        appointment_type=payload.appointment_type,
        scheduled_at=payload.scheduled_at,
        result_notes=payload.result_notes,
    )
    db.add(appointment)
    db.flush()
    queue_appointment_calendar_sync(db, appointment)
    db.commit()
    db.refresh(appointment)
    return appointment


def list_appointments(
    db: Session,
    owner_id: UUID | None = None,
    customer_id: UUID | None = None,
    status: AppointmentStatus | None = None,
) -> list[CustomerAppointment]:
    stmt = select(CustomerAppointment).join(
        Customer,
        Customer.customer_id == CustomerAppointment.customer_id,
    )
    if owner_id:
        stmt = stmt.where(Customer.owner_id == owner_id)
    if customer_id:
        stmt = stmt.where(CustomerAppointment.customer_id == customer_id)
    if status:
        stmt = stmt.where(CustomerAppointment.status == status)
    return list(db.scalars(stmt.order_by(CustomerAppointment.scheduled_at.desc())).all())


def list_appointment_changes(db: Session, appointment_id: UUID) -> list[CustomerAppointmentChange]:
    return list(
        db.scalars(
            select(CustomerAppointmentChange)
            .where(CustomerAppointmentChange.appointment_id == appointment_id)
            .order_by(CustomerAppointmentChange.changed_at.desc(), CustomerAppointmentChange.change_id.desc())
        ).all()
    )


def sync_appointment_from_followup(db: Session, followup: CustomerFollowup) -> CustomerAppointment | None:
    stage_to_type = {
        CustomerStage.INVITED_WAIT_VISIT: AppointmentType.VISIT,
        CustomerStage.CONTACTED_WAIT_TRIAL: AppointmentType.TRIAL,
        CustomerStage.VISITED_WAIT_TRIAL: AppointmentType.TRIAL,
    }
    appointment_type = stage_to_type.get(followup.stage_at_followup)
    if not appointment_type:
        return None

    appointment = db.scalar(
        select(CustomerAppointment).where(CustomerAppointment.source_followup_id == followup.followup_id).limit(1)
    )
    if appointment:
        appointment.appointment_type = appointment_type
        appointment.scheduled_at = followup.next_followup_at
        appointment.result_notes = followup.communication_summary or followup.surface_feedback
    else:
        appointment = CustomerAppointment(
            customer_id=followup.customer_id,
            consultant_id=followup.consultant_id,
            source_followup_id=followup.followup_id,
            appointment_type=appointment_type,
            scheduled_at=followup.next_followup_at,
            result_notes=followup.communication_summary or followup.surface_feedback,
        )
    db.add(appointment)
    db.flush()
    queue_appointment_calendar_sync(db, appointment)
    db.commit()
    db.refresh(appointment)
    return appointment


def _target_stage(appointment: CustomerAppointment, status: AppointmentStatus | None) -> CustomerStage | None:
    if status == AppointmentStatus.ARRIVED:
        return CustomerStage.VISITED_WAIT_TRIAL
    if status == AppointmentStatus.COMPLETED:
        if appointment.appointment_type == AppointmentType.TRIAL:
            return CustomerStage.TRIAL_WAIT_PLAN
        return CustomerStage.VISITED_WAIT_TRIAL
    return None


def _can_advance_to(current_stage: CustomerStage, target_stage: CustomerStage) -> bool:
    current_rank = ACTIVE_STAGE_RANK.get(current_stage)
    target_rank = ACTIVE_STAGE_RANK.get(target_stage)
    return current_rank is not None and target_rank is not None and target_rank > current_rank


def update_appointment(
    db: Session,
    appointment: CustomerAppointment,
    customer: Customer,
    payload: AppointmentUpdate,
    changed_by: UUID,
) -> CustomerAppointment:
    previous_status = appointment.status
    previous_scheduled_at = appointment.scheduled_at
    previous_result_notes = appointment.result_notes
    values = payload.model_dump(exclude_unset=True)
    new_status = values.get("status")
    if new_status == AppointmentStatus.RESCHEDULED:
        new_time = values.get("rescheduled_to") or values.get("scheduled_at")
        if new_time:
            appointment.rescheduled_to = new_time
            appointment.scheduled_at = new_time
    for field, value in values.items():
        if field == "rescheduled_to" and new_status == AppointmentStatus.RESCHEDULED:
            continue
        if field == "scheduled_at" and new_status == AppointmentStatus.RESCHEDULED:
            continue
        setattr(appointment, field, value)

    target_stage = _target_stage(appointment, new_status)
    if target_stage and _can_advance_to(customer.current_stage, target_stage):
        db.add(
            CustomerStageLog(
                customer_id=customer.customer_id,
                from_stage=customer.current_stage,
                to_stage=target_stage,
                changed_by=changed_by,
                reason=f"登记邀约结果：{appointment.appointment_type.value}/{new_status.value}",
                created_at=datetime.now(timezone.utc),
            )
        )
        customer.current_stage = target_stage

    if (
        appointment.status != previous_status
        or appointment.scheduled_at != previous_scheduled_at
        or appointment.result_notes != previous_result_notes
    ):
        if appointment.status == AppointmentStatus.RESCHEDULED and appointment.scheduled_at != previous_scheduled_at:
            change_type = "rescheduled"
        elif appointment.scheduled_at != previous_scheduled_at:
            change_type = "time_changed"
        elif appointment.status != previous_status:
            change_type = "status_changed"
        else:
            change_type = "notes_updated"
        db.add(
            CustomerAppointmentChange(
                appointment_id=appointment.appointment_id,
                customer_id=appointment.customer_id,
                changed_by=changed_by,
                change_type=change_type,
                from_status=previous_status,
                to_status=appointment.status,
                from_scheduled_at=previous_scheduled_at,
                to_scheduled_at=appointment.scheduled_at,
                from_result_notes=previous_result_notes,
                to_result_notes=appointment.result_notes,
            )
        )

    db.add(customer)
    db.add(appointment)
    db.flush()
    queue_appointment_calendar_sync(db, appointment)
    db.commit()
    db.refresh(appointment)
    return appointment

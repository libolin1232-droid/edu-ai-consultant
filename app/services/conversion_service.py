from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.conversion import (
    ConversionOutcomeStatus,
    CustomerConversionOutcome,
    CustomerConversionOutcomeHistory,
)
from app.models.customer import Customer, CustomerStage, CustomerStageLog
from app.schemas.conversion import CustomerConversionOutcomeUpsert
from app.services.system_service import add_audit_log


STATUS_TO_STAGE = {
    ConversionOutcomeStatus.WON: CustomerStage.WON,
    ConversionOutcomeStatus.LOST: CustomerStage.LOST,
    ConversionOutcomeStatus.PAUSED: CustomerStage.PAUSED,
}


def _normalized_outcome_values(payload: CustomerConversionOutcomeUpsert) -> dict:
    values = payload.model_dump()
    if payload.status != ConversionOutcomeStatus.WON:
        values.update(course_name=None, deal_amount=None, lesson_hours=None)
    if payload.status != ConversionOutcomeStatus.LOST:
        values.update(loss_reason=None, can_reactivate=None)
    if payload.status != ConversionOutcomeStatus.PAUSED:
        values["pause_until"] = None
    return values


def get_conversion_outcome(db: Session, customer_id: UUID) -> CustomerConversionOutcome | None:
    return db.scalar(
        select(CustomerConversionOutcome).where(CustomerConversionOutcome.customer_id == customer_id)
    )


def list_conversion_outcome_history(
    db: Session,
    customer_id: UUID,
) -> list[CustomerConversionOutcomeHistory]:
    return list(
        db.scalars(
            select(CustomerConversionOutcomeHistory)
            .where(CustomerConversionOutcomeHistory.customer_id == customer_id)
            .order_by(CustomerConversionOutcomeHistory.reactivated_at.desc())
        ).all()
    )


def reactivate_lost_customer(
    db: Session,
    customer: Customer,
    recorded_by: UUID,
    to_stage: CustomerStage,
    reason: str,
) -> Customer:
    outcome = get_conversion_outcome(db, customer.customer_id)
    if not outcome or outcome.status != ConversionOutcomeStatus.LOST or customer.current_stage != CustomerStage.LOST:
        raise ValueError("只有当前正式结果为已流失的客户可以重新激活。")
    if outcome.can_reactivate is not True:
        raise ValueError("该客户尚未标记为可重新激活，请先修改流失结果。")
    if to_stage not in {CustomerStage.FIRST_CONTACT, CustomerStage.CONTACTED_WAIT_INVITE}:
        raise ValueError("重新激活只能恢复到首次接触或待邀约阶段。")

    history = CustomerConversionOutcomeHistory(
        original_outcome_id=outcome.outcome_id,
        customer_id=outcome.customer_id,
        status=outcome.status,
        course_name=outcome.course_name,
        deal_amount=outcome.deal_amount,
        lesson_hours=outcome.lesson_hours,
        loss_reason=outcome.loss_reason,
        can_reactivate=outcome.can_reactivate,
        pause_until=outcome.pause_until,
        notes=outcome.notes,
        recorded_by=outcome.recorded_by,
        outcome_created_at=outcome.created_at,
        outcome_updated_at=outcome.updated_at,
        reactivated_by=recorded_by,
        reactivated_to_stage=to_stage.value,
        reactivation_reason=reason.strip(),
    )
    db.add(history)
    db.add(
        CustomerStageLog(
            customer_id=customer.customer_id,
            from_stage=customer.current_stage,
            to_stage=to_stage,
            changed_by=recorded_by,
            reason=f"重新激活流失客户：{reason.strip()}",
            created_at=datetime.now(timezone.utc),
        )
    )
    customer.current_stage = to_stage
    db.add(customer)
    db.delete(outcome)
    db.flush()
    add_audit_log(
        db,
        action="customer.reactivate_lost_outcome",
        entity_type="customer",
        entity_id=customer.customer_id,
        actor_id=recorded_by,
        summary="重新激活已流失客户",
        details={
            "previous_outcome_status": ConversionOutcomeStatus.LOST.value,
            "reactivated_to_stage": to_stage.value,
            "history_id": str(history.history_id),
        },
    )
    db.commit()
    db.refresh(customer)
    return customer


def clear_paused_conversion_outcome(
    db: Session,
    customer: Customer,
    recorded_by: UUID,
    resumed_stage: CustomerStage,
) -> bool:
    outcome = get_conversion_outcome(db, customer.customer_id)
    if not outcome or outcome.status != ConversionOutcomeStatus.PAUSED:
        return False
    pause_until = outcome.pause_until
    db.delete(outcome)
    add_audit_log(
        db,
        action="customer.resume_paused_outcome",
        entity_type="customer",
        entity_id=customer.customer_id,
        actor_id=recorded_by,
        summary="有效沟通后恢复暂缓客户",
        details={"previous_pause_until": pause_until, "resumed_stage": resumed_stage.value},
    )
    return True


def upsert_conversion_outcome(
    db: Session,
    customer: Customer,
    payload: CustomerConversionOutcomeUpsert,
    recorded_by: UUID,
) -> CustomerConversionOutcome:
    outcome = get_conversion_outcome(db, customer.customer_id)
    previous_status = outcome.status if outcome else None
    values = _normalized_outcome_values(payload)
    if outcome:
        for field, value in values.items():
            setattr(outcome, field, value)
        outcome.recorded_by = recorded_by
    else:
        outcome = CustomerConversionOutcome(
            customer_id=customer.customer_id,
            recorded_by=recorded_by,
            **values,
        )

    target_stage = STATUS_TO_STAGE[payload.status]
    if customer.current_stage != target_stage:
        db.add(
            CustomerStageLog(
                customer_id=customer.customer_id,
                from_stage=customer.current_stage,
                to_stage=target_stage,
                changed_by=recorded_by,
                reason=f"登记客户结果：{payload.status.value}",
                created_at=datetime.now(timezone.utc),
            )
        )
        customer.current_stage = target_stage

    db.add(customer)
    db.add(outcome)
    add_audit_log(
        db,
        action="customer.save_outcome",
        entity_type="customer",
        entity_id=customer.customer_id,
        actor_id=recorded_by,
        summary="登记或修改客户结果",
        details={
            "previous_outcome_status": previous_status.value if previous_status else None,
            "outcome_status": payload.status.value,
            "customer_stage": target_stage.value,
        },
    )
    db.commit()
    db.refresh(outcome)
    return outcome

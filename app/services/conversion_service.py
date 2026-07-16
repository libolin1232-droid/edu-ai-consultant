from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.conversion import ConversionOutcomeStatus, CustomerConversionOutcome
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

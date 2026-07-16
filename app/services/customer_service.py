from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.customer import Customer, CustomerStage, CustomerStageLog
from app.schemas.customer import CustomerCreate, CustomerUpdate


def create_customer(db: Session, payload: CustomerCreate, owner_id: UUID) -> Customer:
    customer = Customer(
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

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.customer import Customer, CustomerStage, CustomerStageLog
from app.models.followup import CustomerFollowup
from app.schemas.followup import FollowupCreate, FollowupParseResponse, FollowupUpdate
from app.services.conversion_service import clear_paused_conversion_outcome


def create_followup(
    db: Session,
    payload: FollowupCreate,
    consultant_id,
    customer: Customer,
) -> CustomerFollowup:
    if (
        payload.is_valid_contact
        and customer.current_stage in {CustomerStage.WON, CustomerStage.LOST}
        and payload.stage_at_followup != customer.current_stage
    ):
        current_label = "已成交" if customer.current_stage == CustomerStage.WON else "已流失"
        raise ValueError(
            f"客户当前为{current_label}，不能通过普通跟进改回其他阶段；请先在客户详情修改正式结果。"
        )
    if payload.stage_at_followup == CustomerStage.WON and customer.current_stage != CustomerStage.WON:
        raise ValueError("成交必须先通过客户结果登记；只有已成交客户可以记录成交后维护。")
    was_paused = customer.current_stage == CustomerStage.PAUSED
    followup = CustomerFollowup(
        consultant_id=consultant_id,
        **payload.model_dump(),
    )
    db.add(followup)
    if payload.is_valid_contact and customer.current_stage != payload.stage_at_followup:
        db.add(
            CustomerStageLog(
                customer_id=customer.customer_id,
                from_stage=customer.current_stage,
                to_stage=payload.stage_at_followup,
                changed_by=consultant_id,
                reason="暂缓客户完成有效沟通后恢复跟进" if was_paused else "保存有效跟进后自动同步客户阶段",
                created_at=datetime.now(timezone.utc),
            )
        )
        customer.current_stage = payload.stage_at_followup
        db.add(customer)
        if was_paused:
            clear_paused_conversion_outcome(
                db=db,
                customer=customer,
                recorded_by=consultant_id,
                resumed_stage=payload.stage_at_followup,
            )
    db.commit()
    db.refresh(followup)
    return followup


def update_followup(db: Session, followup: CustomerFollowup, payload: FollowupUpdate) -> CustomerFollowup:
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(followup, field, value)
    db.add(followup)
    db.commit()
    db.refresh(followup)
    return followup


def parse_followup_input(raw_input_text: str) -> FollowupParseResponse:
    parsed_result: dict[str, str | bool | None] = {
        "student_grade": "初二" if "初二" in raw_input_text else None,
        "intent_subject": "数学" if "数学" in raw_input_text else None,
        "willing_to_visit": True if "来" in raw_input_text or "到店" in raw_input_text else None,
        "primary_objection": "need_consideration" if "考虑" in raw_input_text else None,
    }
    missing_fields = [key for key, value in parsed_result.items() if value is None]
    return FollowupParseResponse(parsed_result=parsed_result, missing_fields=missing_fields)

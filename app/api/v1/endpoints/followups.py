from datetime import date, datetime, time, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.customer import Customer, CustomerStage
from app.models.followup import CustomerFollowup
from app.models.user import User, UserRole
from app.schemas.followup import (
    FollowupCreate,
    FollowupParseRequest,
    FollowupParseResponse,
    FollowupResponse,
    TodayPriorityResponse,
    FollowupUpdate,
)
from app.services.followup_service import create_followup, parse_followup_input, update_followup
from app.services.appointment_service import sync_appointment_from_followup

router = APIRouter()
SUBMISSION_MARKER_PREFIX = "__submission_key__:"


def _priority_target(followup: CustomerFollowup | None, customer: Customer) -> str:
    if not followup:
        return "完成首次有效触达，确认需求和到访可能性"
    if followup.primary_objection == "consultant_not_trusted":
        return "建立专业信任，补充年级重难点后锁定测评"
    if followup.primary_objection == "price_high":
        return "重塑课程价值，确认预算顾虑和决策人"
    if followup.primary_objection == "studying_elsewhere":
        return "做差异化诊断，争取试听对比机会"
    if followup.primary_objection == "distance_far":
        return "强调到访测评价值，降低距离带来的心理成本"
    if followup.primary_objection == "need_consideration":
        return "追问真实原因，明确下一步动作和时间"
    if customer.current_stage == "invited_wait_visit":
        return "确认到访时间，降低爽约风险"
    return followup.next_action


@router.get("/today-priorities", response_model=list[TodayPriorityResponse])
def list_today_priorities(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    target_date: date | None = Query(default=None),
) -> list[TodayPriorityResponse]:
    selected_date = target_date or datetime.now(timezone.utc).date()
    end_of_day = datetime.combine(selected_date, time.max)

    customer_stmt = select(Customer).where(
        Customer.is_deleted.is_(False),
        Customer.current_stage.notin_([CustomerStage.WON, CustomerStage.LOST]),
    )
    if current_user.role == UserRole.CONSULTANT:
        customer_stmt = customer_stmt.where(Customer.owner_id == current_user.user_id)
    customers = db.scalars(customer_stmt).all()

    priorities: list[TodayPriorityResponse] = []
    for customer in customers:
        followup_stmt = (
            select(CustomerFollowup)
            .where(CustomerFollowup.customer_id == customer.customer_id)
            .order_by(CustomerFollowup.followup_time.desc())
            .limit(1)
        )
        latest_followup = db.scalar(followup_stmt)
        due_at = latest_followup.next_followup_at if latest_followup else None
        should_include = due_at is None or due_at.replace(tzinfo=None) <= end_of_day
        if not should_include:
            continue
        priorities.append(
            TodayPriorityResponse(
                customer_id=customer.customer_id,
                parent_name=customer.parent_name,
                student_name=customer.student_name,
                student_grade=customer.student_grade,
                intent_subject=customer.intent_subject,
                phone=customer.phone,
                current_school=customer.current_school,
                current_stage=customer.current_stage,
                followup_id=latest_followup.followup_id if latest_followup else None,
                next_followup_at=due_at,
                next_action=latest_followup.next_action if latest_followup else "首次联系",
                last_objection=latest_followup.primary_objection if latest_followup else None,
                last_summary=latest_followup.communication_summary if latest_followup else None,
                target=_priority_target(latest_followup, customer),
                is_overdue=due_at is not None and due_at.replace(tzinfo=None) < datetime.combine(selected_date, time.min),
                created_at=customer.created_at,
            )
        )

    return priorities[:12]


@router.post("", response_model=FollowupResponse, status_code=status.HTTP_201_CREATED)
def create_followup_endpoint(
    payload: FollowupCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> FollowupResponse:
    customer = db.get(Customer, payload.customer_id)
    if not customer or customer.is_deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found.")
    if current_user.role == UserRole.CONSULTANT and customer.owner_id != current_user.user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Customer access denied.")
    if payload.manual_notes and payload.manual_notes.startswith(SUBMISSION_MARKER_PREFIX):
        existing = db.scalar(
            select(CustomerFollowup)
            .where(
                CustomerFollowup.customer_id == payload.customer_id,
                CustomerFollowup.consultant_id == current_user.user_id,
                CustomerFollowup.manual_notes == payload.manual_notes,
            )
            .order_by(CustomerFollowup.created_at.desc())
            .limit(1)
        )
        if existing:
            sync_appointment_from_followup(db=db, followup=existing)
            return FollowupResponse.model_validate(existing)
    followup = create_followup(
        db=db,
        payload=payload,
        consultant_id=current_user.user_id,
        customer=customer,
    )
    sync_appointment_from_followup(db=db, followup=followup)
    return FollowupResponse.model_validate(followup)


@router.get("", response_model=list[FollowupResponse])
def list_followups(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    customer_id: UUID | None = Query(default=None),
) -> list[FollowupResponse]:
    stmt = select(CustomerFollowup)
    if current_user.role == UserRole.CONSULTANT:
        stmt = stmt.where(CustomerFollowup.consultant_id == current_user.user_id)
    if customer_id:
        stmt = stmt.where(CustomerFollowup.customer_id == customer_id)
    followups = db.scalars(stmt.order_by(CustomerFollowup.followup_time.desc())).all()
    return [FollowupResponse.model_validate(item) for item in followups]


@router.get("/{followup_id}", response_model=FollowupResponse)
def get_followup(
    followup_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> FollowupResponse:
    followup = db.get(CustomerFollowup, followup_id)
    if not followup:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Followup not found.")
    if current_user.role == UserRole.CONSULTANT and followup.consultant_id != current_user.user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Followup access denied.")
    return FollowupResponse.model_validate(followup)


@router.patch("/{followup_id}", response_model=FollowupResponse)
def update_followup_endpoint(
    followup_id: UUID,
    payload: FollowupUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> FollowupResponse:
    followup = db.get(CustomerFollowup, followup_id)
    if not followup:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Followup not found.")
    if current_user.role == UserRole.CONSULTANT and followup.consultant_id != current_user.user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Followup access denied.")
    updated = update_followup(db=db, followup=followup, payload=payload)
    sync_appointment_from_followup(db=db, followup=updated)
    return FollowupResponse.model_validate(updated)


@router.post("/parse", response_model=FollowupParseResponse)
def parse_followup(payload: FollowupParseRequest) -> FollowupParseResponse:
    return parse_followup_input(payload.raw_input_text)

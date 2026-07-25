from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.core.workspace_context import WorkspaceActor
from app.models.customer import Customer
from app.models.followup import CustomerFollowup
from app.models.user import UserRole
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
from app.services.task_service import build_task_center
from app.services.customer_access_policy import CustomerAction, can_access_customer

router = APIRouter()
SUBMISSION_MARKER_PREFIX = "__submission_key__:"


@router.get("/today-priorities", response_model=list[TodayPriorityResponse])
def list_today_priorities(
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> list[TodayPriorityResponse]:
    task_center = build_task_center(db=db, current_user=current_user)
    supported_types = {
        "first_touch",
        "today_followup",
        "overdue_followup",
        "plan_after_trial",
        "schedule_trial",
        "close_quote",
        "appointment_recovery",
        "weekly_maintenance",
        "pause_reactivation",
        "lost_reactivation",
    }
    priorities: list[TodayPriorityResponse] = []
    for task in task_center.items:
        if task.task_type not in supported_types or not task.customer_id:
            continue
        customer = db.get(Customer, task.customer_id)
        if not customer:
            continue
        followup_stmt = (
            select(CustomerFollowup)
            .where(CustomerFollowup.customer_id == customer.customer_id)
            .order_by(CustomerFollowup.followup_time.desc())
            .limit(1)
        )
        latest_followup = db.scalar(followup_stmt)
        due_at = task.due_at
        priorities.append(
            TodayPriorityResponse(
                task_id=task.task_id,
                task_type=task.task_type,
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
                next_action=task.suggested_action,
                last_objection=latest_followup.primary_objection if latest_followup else None,
                last_summary=latest_followup.communication_summary if latest_followup else None,
                target=task.title,
                is_overdue=task.is_overdue,
                created_at=customer.created_at,
            )
        )

    return priorities[:12]


@router.post("", response_model=FollowupResponse, status_code=status.HTTP_201_CREATED)
def create_followup_endpoint(
    payload: FollowupCreate,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> FollowupResponse:
    customer = db.get(Customer, payload.customer_id)
    if not customer or customer.is_deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found.")
    if not can_access_customer(current_user, customer, CustomerAction.EDIT):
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
    try:
        followup = create_followup(
            db=db,
            payload=payload,
            consultant_id=current_user.user_id,
            customer=customer,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    sync_appointment_from_followup(db=db, followup=followup)
    return FollowupResponse.model_validate(followup)


@router.get("", response_model=list[FollowupResponse])
def list_followups(
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
    customer_id: UUID | None = Query(default=None),
) -> list[FollowupResponse]:
    stmt = select(CustomerFollowup).join(
        Customer,
        Customer.customer_id == CustomerFollowup.customer_id,
    )
    if current_user.role == UserRole.CONSULTANT:
        stmt = stmt.where(Customer.owner_id == current_user.user_id)
    if customer_id:
        stmt = stmt.where(CustomerFollowup.customer_id == customer_id)
    followups = db.scalars(stmt.order_by(CustomerFollowup.followup_time.desc())).all()
    return [FollowupResponse.model_validate(item) for item in followups]


@router.get("/{followup_id}", response_model=FollowupResponse)
def get_followup(
    followup_id: UUID,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> FollowupResponse:
    followup = db.get(CustomerFollowup, followup_id)
    if not followup:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Followup not found.")
    customer = db.get(Customer, followup.customer_id)
    if not customer or not can_access_customer(
        current_user,
        customer,
        CustomerAction.VIEW,
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Followup access denied.")
    return FollowupResponse.model_validate(followup)


@router.patch("/{followup_id}", response_model=FollowupResponse)
def update_followup_endpoint(
    followup_id: UUID,
    payload: FollowupUpdate,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> FollowupResponse:
    followup = db.get(CustomerFollowup, followup_id)
    if not followup:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Followup not found.")
    customer = db.get(Customer, followup.customer_id)
    if not customer or not can_access_customer(
        current_user,
        customer,
        CustomerAction.EDIT,
    ) or followup.consultant_id != current_user.user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Followup access denied.")
    updated = update_followup(db=db, followup=followup, payload=payload)
    sync_appointment_from_followup(db=db, followup=updated)
    return FollowupResponse.model_validate(updated)


@router.post("/parse", response_model=FollowupParseResponse)
def parse_followup(payload: FollowupParseRequest) -> FollowupParseResponse:
    return parse_followup_input(payload.raw_input_text)

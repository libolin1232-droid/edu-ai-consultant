from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.customer import Customer
from app.models.followup import CustomerFollowup
from app.models.user import User, UserRole
from app.schemas.followup import (
    FollowupCreate,
    FollowupParseRequest,
    FollowupParseResponse,
    FollowupResponse,
    FollowupUpdate,
)
from app.services.followup_service import create_followup, parse_followup_input, update_followup

router = APIRouter()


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
    followup = create_followup(db=db, payload=payload, consultant_id=current_user.user_id)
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
    return FollowupResponse.model_validate(updated)


@router.post("/parse", response_model=FollowupParseResponse)
def parse_followup(payload: FollowupParseRequest) -> FollowupParseResponse:
    return parse_followup_input(payload.raw_input_text)

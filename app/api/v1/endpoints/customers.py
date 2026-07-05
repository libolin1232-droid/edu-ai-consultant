from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db, require_manager_or_admin
from app.models.customer import Customer
from app.models.user import User, UserRole
from app.schemas.customer import (
    CustomerCreate,
    CustomerListItem,
    CustomerResponse,
    CustomerStageTransitionRequest,
    CustomerUpdate,
)
from app.services.customer_service import create_customer, transition_customer_stage, update_customer

router = APIRouter()


@router.post("", response_model=CustomerResponse, status_code=status.HTTP_201_CREATED)
def create_customer_endpoint(
    payload: CustomerCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CustomerResponse:
    owner_id = payload.owner_id or current_user.user_id
    if current_user.role == UserRole.CONSULTANT and owner_id != current_user.user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot assign other owners.")
    customer = create_customer(db=db, payload=payload, owner_id=owner_id)
    return CustomerResponse.model_validate(customer)


@router.get("", response_model=list[CustomerListItem])
def list_customers(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    stage: str | None = Query(default=None),
) -> list[CustomerListItem]:
    stmt = select(Customer).where(Customer.is_deleted.is_(False))
    if current_user.role == UserRole.CONSULTANT:
        stmt = stmt.where(Customer.owner_id == current_user.user_id)
    if stage:
        stmt = stmt.where(Customer.current_stage == stage)
    customers = db.scalars(stmt.order_by(Customer.created_at.desc())).all()
    return [CustomerListItem.model_validate(item) for item in customers]


@router.get("/{customer_id}", response_model=CustomerResponse)
def get_customer(
    customer_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CustomerResponse:
    customer = db.get(Customer, customer_id)
    if not customer or customer.is_deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found.")
    if current_user.role == UserRole.CONSULTANT and customer.owner_id != current_user.user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Customer access denied.")
    return CustomerResponse.model_validate(customer)


@router.patch("/{customer_id}", response_model=CustomerResponse)
def update_customer_endpoint(
    customer_id: UUID,
    payload: CustomerUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CustomerResponse:
    customer = db.get(Customer, customer_id)
    if not customer or customer.is_deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found.")
    if current_user.role == UserRole.CONSULTANT and customer.owner_id != current_user.user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Customer access denied.")
    updated = update_customer(db=db, customer=customer, payload=payload)
    return CustomerResponse.model_validate(updated)


@router.post("/{customer_id}/stage-transition", response_model=CustomerResponse)
def transition_customer_stage_endpoint(
    customer_id: UUID,
    payload: CustomerStageTransitionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> CustomerResponse:
    customer = db.get(Customer, customer_id)
    if not customer or customer.is_deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found.")
    updated = transition_customer_stage(
        db=db,
        customer=customer,
        to_stage=payload.to_stage,
        changed_by=current_user.user_id,
        reason=payload.reason,
    )
    return CustomerResponse.model_validate(updated)

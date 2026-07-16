from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db, require_manager_or_admin
from app.models.customer import Customer
from app.models.followup import CustomerFollowup
from app.models.user import User, UserRole, UserStatus
from app.schemas.customer import (
    CustomerCreate,
    CustomerFeatureReadinessResponse,
    CustomerListItem,
    CustomerOwnerTransferRequest,
    CustomerOwnerTransferResponse,
    CustomerProfileCompletenessResponse,
    CustomerResponse,
    CustomerStageTransitionRequest,
    CustomerUpdate,
)
from app.schemas.conversion import (
    CustomerConversionOutcomeHistoryResponse,
    CustomerConversionOutcomeResponse,
    CustomerConversionOutcomeUpsert,
    CustomerLostReactivationRequest,
)
from app.services.conversion_service import (
    get_conversion_outcome,
    list_conversion_outcome_history,
    reactivate_lost_customer,
    upsert_conversion_outcome,
)
from app.services.customer_service import (
    create_customer,
    transfer_customer_owner,
    transition_customer_stage,
    update_customer,
)
from app.services.customer_profile_service import analyze_customer_profile
from app.services.customer_feature_readiness_service import analyze_customer_feature_readiness

router = APIRouter()


def _accessible_customer(customer_id: UUID, db: Session, current_user: User) -> Customer:
    customer = db.get(Customer, customer_id)
    if not customer or customer.is_deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found.")
    if current_user.role == UserRole.CONSULTANT and customer.owner_id != current_user.user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Customer access denied.")
    return customer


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
    rows: list[CustomerListItem] = []
    for customer in customers:
        latest_followup = db.scalar(
            select(CustomerFollowup)
            .where(CustomerFollowup.customer_id == customer.customer_id)
            .order_by(CustomerFollowup.followup_time.desc())
            .limit(1)
        )
        item = CustomerListItem.model_validate(customer)
        if latest_followup:
            item.last_followup_at = latest_followup.followup_time
            item.next_followup_at = latest_followup.next_followup_at
            item.last_followup_id = latest_followup.followup_id
            item.last_objection = latest_followup.primary_objection.value
        return_item = item
        rows.append(return_item)
    return rows


@router.get("/{customer_id}", response_model=CustomerResponse)
def get_customer(
    customer_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CustomerResponse:
    customer = _accessible_customer(customer_id, db, current_user)
    return CustomerResponse.model_validate(customer)


@router.get("/{customer_id}/profile-completeness", response_model=CustomerProfileCompletenessResponse)
def get_customer_profile_completeness(
    customer_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CustomerProfileCompletenessResponse:
    customer = _accessible_customer(customer_id, db, current_user)
    return CustomerProfileCompletenessResponse(**analyze_customer_profile(customer))


@router.get("/{customer_id}/feature-readiness", response_model=CustomerFeatureReadinessResponse)
def get_customer_feature_readiness(
    customer_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CustomerFeatureReadinessResponse:
    customer = _accessible_customer(customer_id, db, current_user)
    return CustomerFeatureReadinessResponse(**analyze_customer_feature_readiness(db, customer))


@router.get("/{customer_id}/outcome", response_model=CustomerConversionOutcomeResponse | None)
def get_customer_outcome(
    customer_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CustomerConversionOutcomeResponse | None:
    customer = _accessible_customer(customer_id, db, current_user)
    outcome = get_conversion_outcome(db, customer.customer_id)
    return CustomerConversionOutcomeResponse.model_validate(outcome) if outcome else None


@router.get("/{customer_id}/outcome-history", response_model=list[CustomerConversionOutcomeHistoryResponse])
def get_customer_outcome_history(
    customer_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[CustomerConversionOutcomeHistoryResponse]:
    customer = _accessible_customer(customer_id, db, current_user)
    return [
        CustomerConversionOutcomeHistoryResponse.model_validate(item)
        for item in list_conversion_outcome_history(db, customer.customer_id)
    ]


@router.put("/{customer_id}/outcome", response_model=CustomerConversionOutcomeResponse)
def save_customer_outcome(
    customer_id: UUID,
    payload: CustomerConversionOutcomeUpsert,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CustomerConversionOutcomeResponse:
    customer = _accessible_customer(customer_id, db, current_user)
    outcome = upsert_conversion_outcome(
        db=db,
        customer=customer,
        payload=payload,
        recorded_by=current_user.user_id,
    )
    return CustomerConversionOutcomeResponse.model_validate(outcome)


@router.post("/{customer_id}/transfer-owner", response_model=CustomerOwnerTransferResponse)
def transfer_customer_owner_endpoint(
    customer_id: UUID,
    payload: CustomerOwnerTransferRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> CustomerOwnerTransferResponse:
    customer = _accessible_customer(customer_id, db, current_user)
    to_owner = db.get(User, payload.to_owner_id)
    if not to_owner or to_owner.role != UserRole.CONSULTANT or to_owner.status != UserStatus.ACTIVE:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="新负责人必须是启用中的咨询师账号。")
    try:
        transfer = transfer_customer_owner(
            db=db,
            customer=customer,
            to_owner=to_owner,
            changed_by=current_user.user_id,
            reason=payload.reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    return CustomerOwnerTransferResponse.model_validate(transfer)


@router.post("/{customer_id}/reactivate", response_model=CustomerResponse)
def reactivate_customer(
    customer_id: UUID,
    payload: CustomerLostReactivationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CustomerResponse:
    customer = _accessible_customer(customer_id, db, current_user)
    try:
        customer = reactivate_lost_customer(
            db=db,
            customer=customer,
            recorded_by=current_user.user_id,
            to_stage=payload.to_stage,
            reason=payload.reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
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

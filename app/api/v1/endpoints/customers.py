from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db, require_manager_or_admin
from app.core.workspace_context import WorkspaceActor
from app.models.customer import Customer
from app.models.followup import CustomerFollowup
from app.models.user import UserRole
from app.schemas.customer import (
    CustomerCreate,
    CustomerFeatureReadinessResponse,
    CustomerListItem,
    CustomerOwnerBulkTransferRequest,
    CustomerOwnerBulkTransferResponse,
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
from app.services.customer_access_policy import (
    CustomerAction,
    can_access_customer,
)
from app.services.workspace_service import require_active_consultant_member

router = APIRouter()


def _accessible_customer(
    customer_id: UUID,
    db: Session,
    current_user: WorkspaceActor,
    *,
    action: CustomerAction = CustomerAction.VIEW,
) -> Customer:
    customer = db.get(Customer, customer_id)
    if not customer or customer.is_deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found.")
    if not can_access_customer(current_user, customer, action):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Customer access denied.")
    return customer


def _customer_response(
    customer: Customer,
    current_user: WorkspaceActor,
) -> CustomerResponse:
    response = CustomerResponse.model_validate(customer)
    response.can_edit = can_access_customer(current_user, customer, CustomerAction.EDIT)
    response.can_assign = can_access_customer(current_user, customer, CustomerAction.ASSIGN)
    return response


@router.post("", response_model=CustomerResponse, status_code=status.HTTP_201_CREATED)
def create_customer_endpoint(
    payload: CustomerCreate,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> CustomerResponse:
    if current_user.role == UserRole.CONSULTANT:
        if payload.owner_id and payload.owner_id != current_user.user_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot assign other owners.")
        owner_id = current_user.user_id
        pool_manager_id = None
    elif current_user.role == UserRole.CONSULTANT_MANAGER:
        owner_id = payload.owner_id or current_user.user_id
        pool_manager_id = None if payload.owner_id else current_user.user_id
        if payload.owner_id:
            try:
                require_active_consultant_member(
                    db,
                    workspace_id=current_user.workspace_id,
                    user_id=owner_id,
                )
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=str(exc),
                ) from exc
    elif current_user.role == UserRole.PRINCIPAL or current_user.is_workspace_owner:
        if payload.owner_id and payload.owner_id != current_user.user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="管理账号新建个人客户时不能直接指定给其他员工，请先建到本人名下。",
            )
        owner_id = current_user.user_id
        pool_manager_id = None
    else:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="当前账号不能新建客户。",
        )
    try:
        customer = create_customer(
            db=db,
            payload=payload,
            workspace_id=current_user.workspace_id,
            owner_id=owner_id,
            pool_manager_id=pool_manager_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    return _customer_response(customer, current_user)


@router.get("", response_model=list[CustomerListItem])
def list_customers(
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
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
        item.can_edit = can_access_customer(current_user, customer, CustomerAction.EDIT)
        item.can_assign = can_access_customer(current_user, customer, CustomerAction.ASSIGN)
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
    current_user: WorkspaceActor = Depends(get_current_user),
) -> CustomerResponse:
    customer = _accessible_customer(customer_id, db, current_user)
    return _customer_response(customer, current_user)


@router.get("/{customer_id}/profile-completeness", response_model=CustomerProfileCompletenessResponse)
def get_customer_profile_completeness(
    customer_id: UUID,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> CustomerProfileCompletenessResponse:
    customer = _accessible_customer(customer_id, db, current_user)
    return CustomerProfileCompletenessResponse(**analyze_customer_profile(customer))


@router.get("/{customer_id}/feature-readiness", response_model=CustomerFeatureReadinessResponse)
def get_customer_feature_readiness(
    customer_id: UUID,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> CustomerFeatureReadinessResponse:
    customer = _accessible_customer(customer_id, db, current_user)
    return CustomerFeatureReadinessResponse(**analyze_customer_feature_readiness(db, customer))


@router.get("/{customer_id}/outcome", response_model=CustomerConversionOutcomeResponse | None)
def get_customer_outcome(
    customer_id: UUID,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> CustomerConversionOutcomeResponse | None:
    customer = _accessible_customer(customer_id, db, current_user)
    outcome = get_conversion_outcome(db, customer.customer_id)
    return CustomerConversionOutcomeResponse.model_validate(outcome) if outcome else None


@router.get("/{customer_id}/outcome-history", response_model=list[CustomerConversionOutcomeHistoryResponse])
def get_customer_outcome_history(
    customer_id: UUID,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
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
    current_user: WorkspaceActor = Depends(get_current_user),
) -> CustomerConversionOutcomeResponse:
    customer = _accessible_customer(
        customer_id,
        db,
        current_user,
        action=CustomerAction.EDIT,
    )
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
    current_user: WorkspaceActor = Depends(require_manager_or_admin),
) -> CustomerOwnerTransferResponse:
    customer = _accessible_customer(
        customer_id,
        db,
        current_user,
        action=CustomerAction.ASSIGN,
    )
    try:
        to_owner, _ = require_active_consultant_member(
            db,
            workspace_id=current_user.workspace_id,
            user_id=payload.to_owner_id,
        )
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


@router.post("/actions/bulk-transfer-owner", response_model=CustomerOwnerBulkTransferResponse)
def bulk_transfer_customer_owner_endpoint(
    payload: CustomerOwnerBulkTransferRequest,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(require_manager_or_admin),
) -> CustomerOwnerBulkTransferResponse:
    customer_ids = list(dict.fromkeys(payload.customer_ids))
    customers: list[Customer] = []
    for customer_id in customer_ids:
        customer = db.get(Customer, customer_id)
        if not customer or customer.is_deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="批量分配中包含不存在的客户，本次未分配任何客户。",
            )
        if not can_access_customer(current_user, customer, CustomerAction.ASSIGN):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"{customer.parent_name}不在当前账号可分配的资源池中，本次未分配任何客户。",
            )
        customers.append(customer)

    try:
        to_owner, _ = require_active_consultant_member(
            db,
            workspace_id=current_user.workspace_id,
            user_id=payload.to_owner_id,
        )
        transfers = [
            transfer_customer_owner(
                db=db,
                customer=customer,
                to_owner=to_owner,
                changed_by=current_user.user_id,
                reason=payload.reason,
                commit=False,
            )
            for customer in customers
        ]
        db.commit()
        for transfer in transfers:
            db.refresh(transfer)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"{exc} 本次未分配任何客户。",
        ) from exc
    except Exception:
        db.rollback()
        raise

    return CustomerOwnerBulkTransferResponse(
        transferred_count=len(transfers),
        customer_ids=[transfer.customer_id for transfer in transfers],
        transfers=[
            CustomerOwnerTransferResponse.model_validate(transfer)
            for transfer in transfers
        ],
    )


@router.post("/{customer_id}/reactivate", response_model=CustomerResponse)
def reactivate_customer(
    customer_id: UUID,
    payload: CustomerLostReactivationRequest,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> CustomerResponse:
    customer = _accessible_customer(
        customer_id,
        db,
        current_user,
        action=CustomerAction.EDIT,
    )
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
    return _customer_response(customer, current_user)


@router.patch("/{customer_id}", response_model=CustomerResponse)
def update_customer_endpoint(
    customer_id: UUID,
    payload: CustomerUpdate,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> CustomerResponse:
    customer = _accessible_customer(
        customer_id,
        db,
        current_user,
        action=CustomerAction.EDIT,
    )
    updated = update_customer(db=db, customer=customer, payload=payload)
    return _customer_response(updated, current_user)


@router.post("/{customer_id}/stage-transition", response_model=CustomerResponse)
def transition_customer_stage_endpoint(
    customer_id: UUID,
    payload: CustomerStageTransitionRequest,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(require_manager_or_admin),
) -> CustomerResponse:
    customer = _accessible_customer(
        customer_id,
        db,
        current_user,
        action=CustomerAction.EDIT,
    )
    updated = transition_customer_stage(
        db=db,
        customer=customer,
        to_stage=payload.to_stage,
        changed_by=current_user.user_id,
        reason=payload.reason,
    )
    return _customer_response(updated, current_user)

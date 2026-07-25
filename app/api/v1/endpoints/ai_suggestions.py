from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.core.workspace_context import WorkspaceActor
from app.models.ai_suggestion import AISuggestion
from app.models.followup import CustomerFollowup
from app.models.customer import Customer
from app.schemas.ai_suggestion import AISuggestionResponse
from app.services.ai_service import generate_followup_suggestion
from app.services.customer_access_policy import CustomerAction, can_access_customer
from app.services.customer_feature_readiness_service import analyze_customer_feature_readiness

router = APIRouter()


@router.post("/followups/{followup_id}/suggestions", response_model=AISuggestionResponse, status_code=status.HTTP_201_CREATED)
def generate_suggestion_endpoint(
    followup_id: UUID,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> AISuggestionResponse:
    followup = db.get(CustomerFollowup, followup_id)
    if not followup:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Followup not found.")
    customer = db.get(Customer, followup.customer_id)
    if not customer or not can_access_customer(current_user, customer, CustomerAction.EDIT):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Followup access denied.")
    if not followup.is_valid_contact:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="请先完成一次有效沟通。")
    if not customer:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found.")
    readiness = analyze_customer_feature_readiness(db, customer)
    if not readiness["knowledge_ready"]:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=readiness["message"])
    suggestion = generate_followup_suggestion(db=db, followup=followup)
    return AISuggestionResponse.model_validate(suggestion)


@router.get("/followups/{followup_id}/suggestions", response_model=list[AISuggestionResponse])
def list_suggestions(
    followup_id: UUID,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> list[AISuggestionResponse]:
    followup = db.get(CustomerFollowup, followup_id)
    if not followup:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Followup not found.")
    customer = db.get(Customer, followup.customer_id)
    if not customer or not can_access_customer(current_user, customer, CustomerAction.VIEW):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Followup access denied.")
    stmt = select(AISuggestion).where(AISuggestion.followup_id == followup_id).order_by(AISuggestion.created_at.desc())
    suggestions = db.scalars(stmt).all()
    return [AISuggestionResponse.model_validate(item) for item in suggestions]

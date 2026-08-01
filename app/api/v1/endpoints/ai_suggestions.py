from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.core.workspace_context import WorkspaceActor
from app.models.ai_suggestion import AISuggestion
from app.models.followup import CustomerFollowup
from app.models.customer import Customer
from app.schemas.ai_suggestion import (
    AISuggestionFeedbackRequest,
    AISuggestionFeedbackResponse,
    AISuggestionPerformanceResponse,
    AISuggestionResponse,
)
from app.services.ai_service import generate_followup_suggestion
from app.services.ai_suggestion_feedback_service import (
    get_ai_suggestion_feedback,
    get_ai_suggestion_performance,
    save_ai_suggestion_feedback,
)
from app.services.customer_access_policy import CustomerAction, can_access_customer
from app.services.customer_feature_readiness_service import analyze_customer_feature_readiness

router = APIRouter()


def _suggestion_response(db: Session, suggestion: AISuggestion) -> AISuggestionResponse:
    response = AISuggestionResponse.model_validate(suggestion)
    feedback = get_ai_suggestion_feedback(db, suggestion.suggestion_id)
    if feedback:
        response.feedback = AISuggestionFeedbackResponse.model_validate(feedback)
    return response


@router.get("/performance", response_model=AISuggestionPerformanceResponse)
def suggestion_performance(
    days: int = Query(default=30),
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> AISuggestionPerformanceResponse:
    if days not in {7, 30, 90}:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="仅支持近 7 天、30 天或 90 天。",
        )
    return AISuggestionPerformanceResponse(
        **get_ai_suggestion_performance(db, actor=current_user, days=days)
    )


@router.put(
    "/suggestions/{suggestion_id}/feedback",
    response_model=AISuggestionFeedbackResponse,
)
def save_suggestion_feedback(
    suggestion_id: UUID,
    payload: AISuggestionFeedbackRequest,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> AISuggestionFeedbackResponse:
    suggestion = db.get(AISuggestion, suggestion_id)
    if not suggestion:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="AI suggestion not found.",
        )
    customer = db.get(Customer, suggestion.customer_id)
    if not customer or not can_access_customer(
        current_user, customer, CustomerAction.EDIT
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Suggestion feedback access denied.",
        )
    feedback = save_ai_suggestion_feedback(
        db,
        actor=current_user,
        suggestion=suggestion,
        decision=payload.decision,
        reason=payload.reason,
    )
    return AISuggestionFeedbackResponse.model_validate(feedback)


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
    return _suggestion_response(db, suggestion)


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
    return [_suggestion_response(db, item) for item in suggestions]

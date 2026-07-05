from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.ai_suggestion import AISuggestion
from app.models.followup import CustomerFollowup
from app.models.user import User, UserRole
from app.schemas.ai_suggestion import AISuggestionResponse
from app.services.ai_service import generate_followup_suggestion

router = APIRouter()


@router.post("/followups/{followup_id}/suggestions", response_model=AISuggestionResponse, status_code=status.HTTP_201_CREATED)
def generate_suggestion_endpoint(
    followup_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AISuggestionResponse:
    followup = db.get(CustomerFollowup, followup_id)
    if not followup:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Followup not found.")
    if current_user.role == UserRole.CONSULTANT and followup.consultant_id != current_user.user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Followup access denied.")
    suggestion = generate_followup_suggestion(db=db, followup=followup)
    return AISuggestionResponse.model_validate(suggestion)


@router.get("/followups/{followup_id}/suggestions", response_model=list[AISuggestionResponse])
def list_suggestions(
    followup_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[AISuggestionResponse]:
    followup = db.get(CustomerFollowup, followup_id)
    if not followup:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Followup not found.")
    if current_user.role == UserRole.CONSULTANT and followup.consultant_id != current_user.user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Followup access denied.")
    stmt = select(AISuggestion).where(AISuggestion.followup_id == followup_id).order_by(AISuggestion.created_at.desc())
    suggestions = db.scalars(stmt).all()
    return [AISuggestionResponse.model_validate(item) for item in suggestions]

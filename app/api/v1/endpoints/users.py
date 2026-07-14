from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db, require_manager_or_admin
from app.models.user import User
from app.schemas.user import CurrentUserResponse, FeishuBindingUpdate, UserListItem

router = APIRouter()


@router.get("/me", response_model=CurrentUserResponse)
def get_me(current_user: User = Depends(get_current_user)) -> CurrentUserResponse:
    return CurrentUserResponse.model_validate(current_user)


@router.get("", response_model=list[UserListItem])
def list_users(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> list[UserListItem]:
    users = db.scalars(select(User).order_by(User.created_at.asc())).all()
    return [UserListItem.model_validate(user) for user in users]


@router.patch("/{user_id}/feishu-binding", response_model=UserListItem)
def update_feishu_binding(
    user_id: UUID,
    payload: FeishuBindingUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> UserListItem:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    user.feishu_open_id = payload.feishu_open_id
    user.feishu_union_id = payload.feishu_union_id
    db.add(user)
    db.commit()
    db.refresh(user)
    return UserListItem.model_validate(user)

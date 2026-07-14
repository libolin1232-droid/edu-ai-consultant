from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.security import create_access_token, verify_password
from app.models.user import User, UserStatus
from app.schemas.auth import FeishuLoginRequest, TokenResponse, UserLoginRequest
from app.schemas.user import CurrentUserResponse

router = APIRouter()


@router.post("/login", response_model=TokenResponse)
def login(payload: UserLoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    stmt = select(User).where(User.mobile == payload.mobile)
    user = db.scalar(stmt)
    if not user or not user.password_hash:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials.",
        )
    if user.status != UserStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is inactive.",
        )
    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials.",
        )

    token = create_access_token(subject=str(user.user_id))
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=CurrentUserResponse.model_validate(user),
    )


@router.post("/feishu/login", response_model=TokenResponse)
def feishu_login(payload: FeishuLoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    if payload.open_id:
        stmt = select(User).where(User.feishu_open_id == payload.open_id)
    elif payload.union_id:
        stmt = select(User).where(User.feishu_union_id == payload.union_id)
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Feishu open_id or union_id is required before real code exchange is configured.",
        )

    user = db.scalar(stmt)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Feishu account is not bound.")
    if user.status != UserStatus.ACTIVE:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User is inactive.")

    token = create_access_token(subject=str(user.user_id))
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=CurrentUserResponse.model_validate(user),
    )

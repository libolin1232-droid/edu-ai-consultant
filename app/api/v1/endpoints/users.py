from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db, require_manager_or_admin
from app.core.security import hash_password
from app.models.user import User, UserRole, UserStatus
from app.schemas.user import (
    CurrentUserResponse,
    FeishuBindingUpdate,
    PasswordResetRequest,
    UserCreate,
    UserListItem,
    UserUpdate,
)
from app.services.system_service import add_audit_log

router = APIRouter()


def _manageable_roles(current_user: User) -> set[UserRole]:
    if current_user.role == UserRole.ADMIN:
        return set(UserRole)
    if current_user.role == UserRole.PRINCIPAL:
        return {UserRole.CONSULTANT_MANAGER, UserRole.CONSULTANT}
    return {UserRole.CONSULTANT}


def _can_manage_user(current_user: User, target: User) -> bool:
    return current_user.user_id == target.user_id or target.role in _manageable_roles(current_user)


def _require_manage_user(current_user: User, target: User) -> None:
    if not _can_manage_user(current_user, target):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权管理该角色账号。")


def _ensure_unique_fields(
    db: Session,
    *,
    mobile: str | None = None,
    email: str | None = None,
    feishu_open_id: str | None = None,
    feishu_union_id: str | None = None,
    exclude_user_id: UUID | None = None,
) -> None:
    checks = [
        (User.mobile, mobile, "手机号已被其他账号使用。"),
        (User.email, email, "邮箱已被其他账号使用。"),
        (User.feishu_open_id, feishu_open_id, "飞书 open_id 已绑定其他账号。"),
        (User.feishu_union_id, feishu_union_id, "飞书 union_id 已绑定其他账号。"),
    ]
    for field, value, message in checks:
        if not value:
            continue
        stmt = select(User.user_id).where(field == value)
        if exclude_user_id:
            stmt = stmt.where(User.user_id != exclude_user_id)
        if db.scalar(stmt.limit(1)):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=message)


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


@router.post("", response_model=UserListItem, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> UserListItem:
    if payload.role not in _manageable_roles(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权创建该角色账号。")
    _ensure_unique_fields(
        db,
        mobile=payload.mobile,
        email=payload.email,
        feishu_open_id=payload.feishu_open_id,
        feishu_union_id=payload.feishu_union_id,
    )
    user = User(
        name=payload.name,
        mobile=payload.mobile,
        email=payload.email,
        role=payload.role,
        status=UserStatus.ACTIVE,
        password_hash=hash_password(payload.password),
        feishu_open_id=payload.feishu_open_id,
        feishu_union_id=payload.feishu_union_id,
    )
    db.add(user)
    db.flush()
    add_audit_log(
        db,
        action="user.create",
        entity_type="user",
        entity_id=user.user_id,
        actor_id=current_user.user_id,
        summary="创建员工账号",
        details={"role": user.role.value, "status": user.status.value},
    )
    db.commit()
    db.refresh(user)
    return UserListItem.model_validate(user)


@router.patch("/{user_id}", response_model=UserListItem)
def update_user(
    user_id: UUID,
    payload: UserUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> UserListItem:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    _require_manage_user(current_user, user)
    previous_role = user.role
    previous_status = user.status
    values = payload.model_dump(exclude_unset=True)
    if current_user.user_id == user.user_id:
        if values.get("role") and values["role"] != user.role:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="不能修改自己的角色。")
        if values.get("status") == UserStatus.INACTIVE:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="不能停用当前登录账号。")
    new_role = values.get("role")
    if new_role and new_role != user.role and new_role not in _manageable_roles(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权授予该角色。")
    if "name" in values and not values["name"]:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="姓名不能为空。")
    if "mobile" in values and not values["mobile"]:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="手机号不能为空。")
    _ensure_unique_fields(
        db,
        mobile=values.get("mobile"),
        email=values.get("email"),
        feishu_open_id=values.get("feishu_open_id"),
        feishu_union_id=values.get("feishu_union_id"),
        exclude_user_id=user.user_id,
    )
    for field, value in values.items():
        setattr(user, field, value)
    db.add(user)
    db.flush()
    add_audit_log(
        db,
        action="user.update",
        entity_type="user",
        entity_id=user.user_id,
        actor_id=current_user.user_id,
        summary="修改员工账号",
        details={
            "changed_fields": sorted(values),
            "role_before": previous_role.value,
            "role_after": user.role.value,
            "status_before": previous_status.value,
            "status_after": user.status.value,
        },
    )
    db.commit()
    db.refresh(user)
    return UserListItem.model_validate(user)


@router.post("/{user_id}/reset-password", response_model=UserListItem)
def reset_user_password(
    user_id: UUID,
    payload: PasswordResetRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> UserListItem:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    _require_manage_user(current_user, user)
    user.password_hash = hash_password(payload.new_password)
    db.add(user)
    add_audit_log(
        db,
        action="user.reset_password",
        entity_type="user",
        entity_id=user.user_id,
        actor_id=current_user.user_id,
        summary="重置员工密码",
    )
    db.commit()
    db.refresh(user)
    return UserListItem.model_validate(user)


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
    _require_manage_user(current_user, user)
    _ensure_unique_fields(
        db,
        feishu_open_id=payload.feishu_open_id,
        feishu_union_id=payload.feishu_union_id,
        exclude_user_id=user.user_id,
    )
    user.feishu_open_id = payload.feishu_open_id
    user.feishu_union_id = payload.feishu_union_id
    db.add(user)
    add_audit_log(
        db,
        action="user.update_feishu_binding",
        entity_type="user",
        entity_id=user.user_id,
        actor_id=current_user.user_id,
        summary="修改员工飞书绑定",
        details={
            "open_id_bound": bool(payload.feishu_open_id),
            "union_id_bound": bool(payload.feishu_union_id),
        },
    )
    db.commit()
    db.refresh(user)
    return UserListItem.model_validate(user)

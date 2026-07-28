from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db, require_manager_or_admin
from app.core.security import hash_password
from app.core.workspace_context import WorkspaceActor
from app.models.user import User, UserRole, UserStatus
from app.models.workspace import MembershipStatus, WorkspaceMembership
from app.schemas.user import (
    CurrentUserResponse,
    FeishuBindingUpdate,
    PasswordResetRequest,
    UserCreate,
    UserListItem,
    UserUpdate,
)
from app.schemas.offboarding import (
    MemberHandoffDetailResponse,
    MemberHandoffSummaryResponse,
)
from app.schemas.workspace import SupervisorUpdate
from app.services.system_service import add_audit_log
from app.services.offboarding_service import get_member_handoff, list_member_handoffs
from app.services.workspace_member_service import (
    change_workspace_member_role,
    deactivate_workspace_member,
    manageable_member_roles,
    set_consultant_supervisor,
)
from app.services.workspace_service import add_workspace_member

router = APIRouter()


def _can_manage_user(
    current_user: WorkspaceActor,
    target_membership: WorkspaceMembership,
) -> bool:
    if current_user.user_id == target_membership.user_id:
        return True
    if current_user.is_workspace_owner:
        return True
    if current_user.role == UserRole.CONSULTANT_MANAGER:
        return (
            target_membership.role == UserRole.CONSULTANT
            and target_membership.supervisor_user_id == current_user.user_id
        )
    return target_membership.role in manageable_member_roles(current_user)


def _require_manage_user(
    current_user: WorkspaceActor,
    target_membership: WorkspaceMembership,
) -> None:
    if not _can_manage_user(current_user, target_membership):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权管理该角色账号。")


def _membership_for_user(
    db: Session,
    *,
    current_user: WorkspaceActor,
    user_id: UUID,
) -> WorkspaceMembership:
    membership = db.scalar(
        select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == current_user.workspace_id,
            WorkspaceMembership.user_id == user_id,
        )
    )
    if not membership:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    return membership


def _user_list_item(
    user: User,
    membership: WorkspaceMembership,
) -> UserListItem:
    return UserListItem(
        user_id=user.user_id,
        name=user.name,
        mobile=user.mobile,
        email=user.email,
        role=membership.role,
        status=membership.status,
        workspace_id=membership.workspace_id,
        is_workspace_owner=membership.is_owner,
        supervisor_user_id=membership.supervisor_user_id,
        feishu_open_id=user.feishu_open_id,
        feishu_union_id=user.feishu_union_id,
        created_at=user.created_at,
        updated_at=user.updated_at,
    )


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
    current_user: WorkspaceActor = Depends(require_manager_or_admin),
) -> list[UserListItem]:
    rows = db.execute(
        select(User, WorkspaceMembership)
        .join(WorkspaceMembership, WorkspaceMembership.user_id == User.user_id)
        .where(WorkspaceMembership.workspace_id == current_user.workspace_id)
        .order_by(User.created_at.asc())
    ).all()
    return [_user_list_item(user, membership) for user, membership in rows]


@router.post("", response_model=UserListItem, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreate,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(require_manager_or_admin),
) -> UserListItem:
    if current_user.is_personal_workspace:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="个人工作空间不能创建团队成员。",
        )
    if payload.role not in manageable_member_roles(current_user):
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
    membership = add_workspace_member(
        db,
        workspace_id=current_user.workspace_id,
        user=user,
        role=payload.role,
    )
    if payload.role == UserRole.CONSULTANT:
        supervisor_user_id = payload.supervisor_user_id
        if (
            current_user.role == UserRole.CONSULTANT_MANAGER
            and not current_user.is_workspace_owner
        ):
            supervisor_user_id = current_user.user_id
        if supervisor_user_id is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="创建咨询师时必须设置直属主管。",
            )
        try:
            set_consultant_supervisor(
                db,
                actor=current_user,
                membership=membership,
                supervisor_user_id=supervisor_user_id,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc
    elif payload.supervisor_user_id is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="只有咨询师需要设置直属主管。",
        )
    add_audit_log(
        db,
        action="user.create",
        entity_type="user",
        entity_id=user.user_id,
        actor_id=current_user.user_id,
        summary="创建员工账号",
        details={
            "workspace_id": str(current_user.workspace_id),
            "role": membership.role.value,
            "status": membership.status.value,
        },
    )
    db.commit()
    db.refresh(user)
    return _user_list_item(user, membership)


@router.get(
    "/offboarding-handoffs",
    response_model=list[MemberHandoffSummaryResponse],
)
def list_offboarding_handoffs(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(require_manager_or_admin),
) -> list[MemberHandoffSummaryResponse]:
    return [
        MemberHandoffSummaryResponse(**item)
        for item in list_member_handoffs(db, actor=current_user, limit=limit)
    ]


@router.get(
    "/offboarding-handoffs/{handoff_id}",
    response_model=MemberHandoffDetailResponse,
)
def get_offboarding_handoff(
    handoff_id: UUID,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(require_manager_or_admin),
) -> MemberHandoffDetailResponse:
    report = get_member_handoff(db, actor=current_user, handoff_id=handoff_id)
    if not report:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="离职交接批次不存在或无权查看。",
        )
    return MemberHandoffDetailResponse(**report)


@router.patch("/{user_id}", response_model=UserListItem)
def update_user(
    user_id: UUID,
    payload: UserUpdate,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(require_manager_or_admin),
) -> UserListItem:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    membership = _membership_for_user(
        db,
        current_user=current_user,
        user_id=user_id,
    )
    _require_manage_user(current_user, membership)
    previous_role = membership.role
    previous_status = membership.status
    values = payload.model_dump(exclude_unset=True)
    if current_user.user_id == user.user_id:
        if values.get("role") and values["role"] != membership.role:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="不能修改自己的角色。")
        if values.get("status") == UserStatus.INACTIVE:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="不能停用当前登录账号。")
    new_role = values.get("role")
    if (
        new_role
        and new_role != membership.role
        and new_role not in manageable_member_roles(current_user)
    ):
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
    membership_status = values.pop("status", None)
    membership_role = values.pop("role", None)
    for field, value in values.items():
        setattr(user, field, value)
    if (
        membership_role
        and membership_role != membership.role
        and membership_status is not None
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="角色和停用状态不能在同一次操作中修改。",
        )
    if membership_role:
        try:
            change_workspace_member_role(
                db,
                actor=current_user,
                membership=membership,
                new_role=membership_role,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc
        user.role = membership_role
    if membership_status == UserStatus.INACTIVE:
        try:
            deactivate_workspace_member(
                db,
                actor=current_user,
                membership=membership,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc
    elif membership_status == UserStatus.ACTIVE:
        membership.status = MembershipStatus.ACTIVE
    db.add(user)
    db.add(membership)
    db.flush()
    add_audit_log(
        db,
        action="user.update",
        entity_type="user",
        entity_id=user.user_id,
        actor_id=current_user.user_id,
        summary="修改员工账号",
        details={
            "workspace_id": str(current_user.workspace_id),
            "changed_fields": sorted(payload.model_dump(exclude_unset=True)),
            "role_before": previous_role.value,
            "role_after": membership.role.value,
            "status_before": previous_status.value,
            "status_after": membership.status.value,
        },
    )
    db.commit()
    db.refresh(user)
    return _user_list_item(user, membership)


@router.post("/{user_id}/reset-password", response_model=UserListItem)
def reset_user_password(
    user_id: UUID,
    payload: PasswordResetRequest,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(require_manager_or_admin),
) -> UserListItem:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    membership = _membership_for_user(
        db,
        current_user=current_user,
        user_id=user_id,
    )
    _require_manage_user(current_user, membership)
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
    return _user_list_item(user, membership)


@router.patch("/{user_id}/feishu-binding", response_model=UserListItem)
def update_feishu_binding(
    user_id: UUID,
    payload: FeishuBindingUpdate,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(require_manager_or_admin),
) -> UserListItem:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    membership = _membership_for_user(
        db,
        current_user=current_user,
        user_id=user_id,
    )
    _require_manage_user(current_user, membership)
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
    return _user_list_item(user, membership)


@router.patch("/{user_id}/supervisor", response_model=UserListItem)
def update_user_supervisor(
    user_id: UUID,
    payload: SupervisorUpdate,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(require_manager_or_admin),
) -> UserListItem:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )
    membership = _membership_for_user(
        db,
        current_user=current_user,
        user_id=user_id,
    )
    try:
        set_consultant_supervisor(
            db,
            actor=current_user,
            membership=membership,
            supervisor_user_id=payload.supervisor_user_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    db.commit()
    return _user_list_item(user, membership)

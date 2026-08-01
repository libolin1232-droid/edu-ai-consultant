from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.api.errors import workspace_invitation_http_error
from app.core.config import settings
from app.core.security import create_access_token, verify_password
from app.core.workspace_context import WorkspaceActor
from app.models.user import User, UserStatus
from app.models.workspace import (
    MembershipStatus,
    Workspace,
    WorkspaceMembership,
    WorkspaceStatus,
)
from app.schemas.auth import (
    FeishuLoginRequest,
    FeishuOAuthConfigResponse,
    TokenResponse,
    UserLoginRequest,
    WorkspaceOptionResponse,
    WorkspaceSwitchRequest,
)
from app.services.feishu_auth_service import (
    FeishuAuthError,
    exchange_feishu_authorization_code,
    feishu_oauth_ready,
)
from app.schemas.user import CurrentUserResponse
from app.schemas.workspace import (
    WorkspaceInvitationAccept,
    WorkspaceInvitationPreview,
    WorkspaceInvitationPreviewRequest,
)
from app.services.workspace_invitation_service import (
    WorkspaceInvitationError,
    accept_workspace_invitation,
    preview_workspace_invitation,
)
from app.services.workspace_service import create_personal_workspace

router = APIRouter()


def _active_membership(
    db: Session,
    *,
    user_id,
    workspace_id=None,
) -> tuple[WorkspaceMembership, Workspace]:
    stmt = (
        select(WorkspaceMembership, Workspace)
        .join(Workspace, Workspace.workspace_id == WorkspaceMembership.workspace_id)
        .where(
            WorkspaceMembership.user_id == user_id,
            WorkspaceMembership.status == MembershipStatus.ACTIVE,
            Workspace.status == WorkspaceStatus.ACTIVE,
        )
        .order_by(WorkspaceMembership.created_at.asc())
    )
    if workspace_id:
        stmt = stmt.where(WorkspaceMembership.workspace_id == workspace_id)
    row = db.execute(stmt.limit(1)).one_or_none()
    if not row:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="当前账号没有可用的工作空间。",
        )
    return row[0], row[1]


def _login_membership(
    db: Session,
    *,
    user: User,
    workspace_id=None,
) -> tuple[WorkspaceMembership, Workspace]:
    try:
        return _active_membership(
            db,
            user_id=user.user_id,
            workspace_id=workspace_id,
        )
    except HTTPException:
        if workspace_id is not None:
            raise

    has_membership_history = db.scalar(
        select(WorkspaceMembership.membership_id)
        .where(WorkspaceMembership.user_id == user.user_id)
        .limit(1)
    )
    if has_membership_history:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="当前账号没有可用的工作空间。",
        )

    workspace, membership = create_personal_workspace(db, user=user)
    db.commit()
    db.refresh(workspace)
    db.refresh(membership)
    return membership, workspace


def _current_user_response(
    user: User,
    membership: WorkspaceMembership,
    workspace: Workspace,
) -> CurrentUserResponse:
    return CurrentUserResponse(
        user_id=user.user_id,
        name=user.name,
        mobile=user.mobile,
        email=user.email,
        role=membership.role,
        status=user.status,
        feishu_open_id=user.feishu_open_id,
        feishu_union_id=user.feishu_union_id,
        workspace_id=workspace.workspace_id,
        workspace_name=workspace.name,
        workspace_type=workspace.workspace_type,
        is_workspace_owner=membership.is_owner,
        created_at=user.created_at,
        updated_at=user.updated_at,
    )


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

    membership, workspace = _login_membership(
        db,
        user=user,
        workspace_id=payload.workspace_id,
    )
    token = create_access_token(
        subject=str(user.user_id),
        workspace_id=workspace.workspace_id,
    )
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=_current_user_response(user, membership, workspace),
    )


@router.post("/feishu/login", response_model=TokenResponse)
def feishu_login(payload: FeishuLoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    if payload.code:
        try:
            identity = exchange_feishu_authorization_code(payload.code)
        except FeishuAuthError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=str(exc),
            ) from exc
        identifiers = [User.feishu_open_id == identity.open_id]
        if identity.union_id:
            identifiers.append(User.feishu_union_id == identity.union_id)
        users = list(db.scalars(select(User).where(or_(*identifiers))).all())
        if len(users) > 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="飞书身份绑定发生冲突，请管理员检查成员账号。",
            )
        user = users[0] if users else None
    elif (
        settings.feishu_direct_login_enabled
        and settings.app_env.strip().lower() not in {"production", "prod"}
        and (payload.open_id or payload.union_id)
    ):
        if payload.open_id:
            stmt = select(User).where(User.feishu_open_id == payload.open_id)
        else:
            stmt = select(User).where(User.feishu_union_id == payload.union_id)
        user = db.scalar(stmt)
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="请通过飞书授权码登录。",
        )

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="当前飞书账号尚未绑定系统成员，请联系机构管理员。",
        )
    if user.status != UserStatus.ACTIVE:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="当前成员账号已停用。")

    membership, workspace = _login_membership(db, user=user)
    token = create_access_token(
        subject=str(user.user_id),
        workspace_id=workspace.workspace_id,
    )
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=_current_user_response(user, membership, workspace),
    )


@router.get("/feishu/config", response_model=FeishuOAuthConfigResponse)
def feishu_oauth_config() -> FeishuOAuthConfigResponse:
    if not feishu_oauth_ready():
        return FeishuOAuthConfigResponse(
            enabled=False,
            redirect_uri=settings.feishu_oauth_redirect_uri,
            unavailable_reason="飞书免登尚未配置完成，请继续使用演示账号登录。",
        )
    authorization_query = urlencode(
        {
            "client_id": settings.feishu_app_id,
            "response_type": "code",
            "redirect_uri": settings.feishu_oauth_redirect_uri,
        }
    )
    return FeishuOAuthConfigResponse(
        enabled=True,
        authorize_url=f"{settings.feishu_oauth_authorize_url}?{authorization_query}",
        redirect_uri=settings.feishu_oauth_redirect_uri,
    )


@router.post("/invitation-preview", response_model=WorkspaceInvitationPreview)
def invitation_preview(
    payload: WorkspaceInvitationPreviewRequest,
    db: Session = Depends(get_db),
) -> WorkspaceInvitationPreview:
    try:
        preview = preview_workspace_invitation(
            db,
            invite_token=payload.invite_token,
        )
    except WorkspaceInvitationError as exc:
        raise workspace_invitation_http_error(exc) from exc
    return WorkspaceInvitationPreview(**preview)


@router.post("/accept-invitation", response_model=TokenResponse)
def accept_invitation(
    payload: WorkspaceInvitationAccept,
    db: Session = Depends(get_db),
) -> TokenResponse:
    try:
        user, membership, workspace, _ = accept_workspace_invitation(
            db,
            invite_token=payload.invite_token,
            password=payload.password,
            name=payload.name,
        )
    except WorkspaceInvitationError as exc:
        db.rollback()
        raise workspace_invitation_http_error(exc) from exc
    db.commit()
    token = create_access_token(
        subject=str(user.user_id),
        workspace_id=workspace.workspace_id,
    )
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=_current_user_response(user, membership, workspace),
    )


@router.get("/workspaces", response_model=list[WorkspaceOptionResponse])
def list_my_workspaces(
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> list[WorkspaceOptionResponse]:
    rows = db.execute(
        select(WorkspaceMembership, Workspace)
        .join(Workspace, Workspace.workspace_id == WorkspaceMembership.workspace_id)
        .where(
            WorkspaceMembership.user_id == current_user.user_id,
            WorkspaceMembership.status == MembershipStatus.ACTIVE,
            Workspace.status == WorkspaceStatus.ACTIVE,
        )
        .order_by(WorkspaceMembership.created_at.asc())
    ).all()
    return [
        WorkspaceOptionResponse(
            workspace_id=workspace.workspace_id,
            workspace_name=workspace.name,
            workspace_type=workspace.workspace_type,
            role=membership.role,
            is_owner=membership.is_owner,
            is_current=workspace.workspace_id == current_user.workspace_id,
        )
        for membership, workspace in rows
    ]


@router.post("/switch-workspace", response_model=TokenResponse)
def switch_workspace(
    payload: WorkspaceSwitchRequest,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> TokenResponse:
    membership, workspace = _active_membership(
        db,
        user_id=current_user.user_id,
        workspace_id=payload.workspace_id,
    )
    token = create_access_token(
        subject=str(current_user.user_id),
        workspace_id=workspace.workspace_id,
    )
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=_current_user_response(current_user.user, membership, workspace),
    )

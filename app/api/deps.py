from collections.abc import Generator
from uuid import UUID

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.security import decode_access_token
from app.core.workspace_context import WorkspaceActor
from app.db.session import SessionLocal
from app.db.workspace_scope import set_session_workspace
from app.models.user import User, UserRole, UserStatus
from app.models.workspace import (
    MembershipStatus,
    Workspace,
    WorkspaceMembership,
    WorkspaceStatus,
)
from sqlalchemy import select


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_current_user(
    request: Request,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> WorkspaceActor:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing bearer token.",
        )

    token = authorization.split(" ", 1)[1]
    try:
        payload = decode_access_token(token)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token.",
        ) from exc
    user_id = payload.get("sub")
    workspace_id = payload.get("workspace_id")
    if not user_id or not workspace_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload.",
        )

    try:
        parsed_user_id = UUID(user_id)
        parsed_workspace_id = UUID(workspace_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token subject.",
        ) from exc

    user = db.get(User, parsed_user_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found.",
        )
    if user.status != UserStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is inactive.",
        )
    membership = db.scalar(
        select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == parsed_workspace_id,
            WorkspaceMembership.user_id == user.user_id,
            WorkspaceMembership.status == MembershipStatus.ACTIVE,
        )
    )
    workspace = db.get(Workspace, parsed_workspace_id)
    if not membership or not workspace or workspace.status != WorkspaceStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="当前工作空间不可用。",
        )
    set_session_workspace(db, workspace.workspace_id)
    request.state.actor_id = user.user_id
    request.state.workspace_id = workspace.workspace_id
    return WorkspaceActor(user=user, workspace=workspace, membership=membership)


def require_manager_or_admin(
    current_user: WorkspaceActor = Depends(get_current_user),
) -> WorkspaceActor:
    if current_user.is_workspace_owner:
        return current_user
    allowed_roles = {
        UserRole.PRINCIPAL,
        UserRole.CONSULTANT_MANAGER,
        UserRole.ADMIN,
    }
    if current_user.role not in allowed_roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="当前账号没有管理权限。",
        )
    return current_user


def require_admin(
    current_user: WorkspaceActor = Depends(get_current_user),
) -> WorkspaceActor:
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="当前账号没有系统管理权限。",
        )
    return current_user

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.user import User, UserRole, UserStatus
from app.models.workspace import (
    MembershipStatus,
    Workspace,
    WorkspaceMembership,
    WorkspaceStatus,
    WorkspaceType,
)


def create_workspace(
    db: Session,
    *,
    name: str,
    workspace_type: WorkspaceType,
) -> Workspace:
    workspace = Workspace(
        name=name.strip(),
        workspace_type=workspace_type,
        status=WorkspaceStatus.ACTIVE,
    )
    db.add(workspace)
    db.flush()
    return workspace


def add_workspace_member(
    db: Session,
    *,
    workspace_id: UUID,
    user: User,
    role: UserRole,
    is_owner: bool = False,
    supervisor_user_id: UUID | None = None,
) -> WorkspaceMembership:
    membership = WorkspaceMembership(
        workspace_id=workspace_id,
        user_id=user.user_id,
        role=role,
        status=MembershipStatus.ACTIVE,
        is_owner=is_owner,
        supervisor_user_id=supervisor_user_id,
    )
    db.add(membership)
    db.flush()
    return membership


def get_active_membership(
    db: Session,
    *,
    workspace_id: UUID,
    user_id: UUID,
) -> WorkspaceMembership | None:
    return db.scalar(
        select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == workspace_id,
            WorkspaceMembership.user_id == user_id,
            WorkspaceMembership.status == MembershipStatus.ACTIVE,
        )
    )


def require_active_consultant_member(
    db: Session,
    *,
    workspace_id: UUID,
    user_id: UUID,
) -> tuple[User, WorkspaceMembership]:
    user = db.get(User, user_id)
    membership = get_active_membership(
        db,
        workspace_id=workspace_id,
        user_id=user_id,
    )
    if (
        not user
        or user.status != UserStatus.ACTIVE
        or not membership
        or membership.role != UserRole.CONSULTANT
    ):
        raise ValueError("新负责人必须是当前工作空间内启用中的咨询师。")
    return user, membership


def list_active_workspace_users(
    db: Session,
    *,
    workspace_id: UUID,
    roles: set[UserRole] | None = None,
) -> list[User]:
    stmt = (
        select(User)
        .join(
            WorkspaceMembership,
            WorkspaceMembership.user_id == User.user_id,
        )
        .where(
            WorkspaceMembership.workspace_id == workspace_id,
            WorkspaceMembership.status == MembershipStatus.ACTIVE,
            User.status == UserStatus.ACTIVE,
        )
    )
    if roles:
        stmt = stmt.where(WorkspaceMembership.role.in_(roles))
    return list(db.scalars(stmt.order_by(User.created_at.asc())).all())

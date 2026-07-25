from collections.abc import Iterable

from sqlalchemy.orm import Session

from app.db.workspace_scope import set_session_workspace
from app.models.user import User, UserRole
from app.models.workspace import Workspace, WorkspaceType
from app.services.workspace_service import add_workspace_member, create_workspace


def create_team_workspace(
    db: Session,
    *,
    members: Iterable[tuple[User, UserRole]],
    name: str = "测试机构",
    owner: User | None = None,
    supervisor: User | None = None,
) -> Workspace:
    users = [user for user, _ in members]
    db.add_all(users)
    db.flush()
    workspace = create_workspace(
        db,
        name=name,
        workspace_type=WorkspaceType.TEAM,
    )
    for user, role in members:
        add_workspace_member(
            db,
            workspace_id=workspace.workspace_id,
            user=user,
            role=role,
            is_owner=owner is not None and user.user_id == owner.user_id,
            supervisor_user_id=(
                supervisor.user_id
                if supervisor is not None and role == UserRole.CONSULTANT
                else None
            ),
        )
    set_session_workspace(db, workspace.workspace_id)
    return workspace

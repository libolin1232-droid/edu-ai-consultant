from dataclasses import dataclass
from uuid import UUID

from app.models.user import User, UserRole
from app.models.workspace import Workspace, WorkspaceMembership, WorkspaceType


@dataclass(frozen=True)
class WorkspaceActor:
    user: User
    workspace: Workspace
    membership: WorkspaceMembership

    @property
    def user_id(self) -> UUID:
        return self.user.user_id

    @property
    def workspace_id(self) -> UUID:
        return self.workspace.workspace_id

    @property
    def workspace_name(self) -> str:
        return self.workspace.name

    @property
    def workspace_type(self) -> WorkspaceType:
        return self.workspace.workspace_type

    @property
    def role(self) -> UserRole:
        return self.membership.role

    @property
    def is_workspace_owner(self) -> bool:
        return self.membership.is_owner

    @property
    def is_personal_workspace(self) -> bool:
        return self.workspace.workspace_type == WorkspaceType.PERSONAL

    def __getattr__(self, name: str):
        return getattr(self.user, name)

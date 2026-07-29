from pydantic import BaseModel
from uuid import UUID

from app.models.user import UserRole
from app.models.workspace import WorkspaceType
from app.schemas.user import CurrentUserResponse


class UserLoginRequest(BaseModel):
    mobile: str
    password: str
    workspace_id: UUID | None = None


class FeishuLoginRequest(BaseModel):
    code: str | None = None
    open_id: str | None = None
    union_id: str | None = None


class FeishuOAuthConfigResponse(BaseModel):
    enabled: bool
    authorize_url: str | None = None
    redirect_uri: str | None = None
    unavailable_reason: str | None = None


class WorkspaceSwitchRequest(BaseModel):
    workspace_id: UUID


class WorkspaceOptionResponse(BaseModel):
    workspace_id: UUID
    workspace_name: str
    workspace_type: WorkspaceType
    role: UserRole
    is_owner: bool
    is_current: bool


class TokenResponse(BaseModel):
    access_token: str
    token_type: str
    user: CurrentUserResponse

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.models.user import UserRole
from app.models.workspace import InvitationStatus, WorkspaceType


class PersonalWorkspaceCreate(BaseModel):
    name: str | None = Field(default=None, max_length=100)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None


class WorkspaceCreateResponse(BaseModel):
    workspace_id: UUID
    workspace_name: str
    workspace_type: WorkspaceType
    role: UserRole
    is_owner: bool


class WorkspaceInvitationCreate(BaseModel):
    mobile: str = Field(min_length=6, max_length=30)
    role: UserRole = UserRole.CONSULTANT
    supervisor_user_id: UUID | None = None
    expires_in_days: int = Field(default=7, ge=1, le=30)

    @field_validator("mobile")
    @classmethod
    def strip_mobile(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("手机号不能为空。")
        return value


class WorkspaceInvitationItem(BaseModel):
    invitation_id: UUID
    workspace_id: UUID
    mobile: str
    role: UserRole
    supervisor_user_id: UUID | None = None
    status: InvitationStatus
    invited_by: UUID
    accepted_by: UUID | None = None
    expires_at: datetime
    accepted_at: datetime | None = None
    created_at: datetime


class WorkspaceInvitationCreated(WorkspaceInvitationItem):
    invite_token: str


class WorkspaceInvitationAccept(BaseModel):
    invite_token: str = Field(min_length=20, max_length=200)
    password: str = Field(min_length=8, max_length=72)
    name: str | None = Field(default=None, max_length=50)

    @field_validator("invite_token")
    @classmethod
    def strip_invite_token(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("邀请码不能为空。")
        return value

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None


class WorkspaceInvitationPreviewRequest(BaseModel):
    invite_token: str = Field(min_length=20, max_length=200)

    @field_validator("invite_token")
    @classmethod
    def strip_invite_token(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("邀请码不能为空。")
        return value


class WorkspaceInvitationPreview(BaseModel):
    workspace_name: str
    masked_mobile: str
    role: UserRole
    expires_at: datetime
    existing_account: bool


class SupervisorUpdate(BaseModel):
    supervisor_user_id: UUID


class WorkspaceOwnerTransferRequest(BaseModel):
    new_owner_user_id: UUID
    confirm_workspace_name: str = Field(min_length=1, max_length=100)

    @field_validator("confirm_workspace_name")
    @classmethod
    def strip_confirmation(cls, value: str) -> str:
        return value.strip()


class WorkspaceOwnerTransferResponse(BaseModel):
    workspace_id: UUID
    workspace_name: str
    previous_owner_user_id: UUID
    new_owner_user_id: UUID
    new_owner_name: str
    new_owner_role: UserRole

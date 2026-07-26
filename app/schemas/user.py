from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.user import UserRole, UserStatus
from app.models.workspace import MembershipStatus, WorkspaceType


class CurrentUserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: UUID
    name: str
    mobile: str | None = None
    email: str | None = None
    role: UserRole
    workspace_id: UUID
    workspace_name: str
    workspace_type: WorkspaceType
    is_workspace_owner: bool = False
    status: UserStatus
    feishu_open_id: str | None = None
    feishu_union_id: str | None = None
    created_at: datetime
    updated_at: datetime


class UserListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: UUID
    name: str
    mobile: str | None = None
    email: str | None = None
    role: UserRole
    status: MembershipStatus
    workspace_id: UUID
    is_workspace_owner: bool = False
    supervisor_user_id: UUID | None = None
    feishu_open_id: str | None = None
    feishu_union_id: str | None = None
    created_at: datetime
    updated_at: datetime


class FeishuBindingUpdate(BaseModel):
    feishu_open_id: str | None = None
    feishu_union_id: str | None = None


class UserCreate(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    mobile: str = Field(min_length=6, max_length=30)
    email: str | None = Field(default=None, max_length=100)
    role: UserRole = UserRole.CONSULTANT
    password: str = Field(min_length=8, max_length=72)
    supervisor_user_id: UUID | None = None
    feishu_open_id: str | None = Field(default=None, max_length=100)
    feishu_union_id: str | None = Field(default=None, max_length=100)

    @field_validator("name", "mobile")
    @classmethod
    def strip_required_values(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("该字段不能为空。")
        return value

    @field_validator("email", "feishu_open_id", "feishu_union_id")
    @classmethod
    def strip_optional_values(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None


class UserUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=50)
    mobile: str | None = Field(default=None, min_length=6, max_length=30)
    email: str | None = Field(default=None, max_length=100)
    role: UserRole | None = None
    status: UserStatus | None = None
    feishu_open_id: str | None = Field(default=None, max_length=100)
    feishu_union_id: str | None = Field(default=None, max_length=100)

    @field_validator("name", "mobile", "email", "feishu_open_id", "feishu_union_id")
    @classmethod
    def strip_values(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class PasswordResetRequest(BaseModel):
    new_password: str = Field(min_length=8, max_length=72)

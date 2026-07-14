from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.models.user import UserRole, UserStatus


class CurrentUserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: UUID
    name: str
    mobile: str | None = None
    email: str | None = None
    role: UserRole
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
    status: UserStatus
    feishu_open_id: str | None = None
    feishu_union_id: str | None = None
    created_at: datetime
    updated_at: datetime


class FeishuBindingUpdate(BaseModel):
    feishu_open_id: str | None = None
    feishu_union_id: str | None = None

from pydantic import BaseModel

from app.schemas.user import CurrentUserResponse


class UserLoginRequest(BaseModel):
    mobile: str
    password: str


class FeishuLoginRequest(BaseModel):
    code: str | None = None
    open_id: str | None = None
    union_id: str | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str
    user: CurrentUserResponse

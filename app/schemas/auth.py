from pydantic import BaseModel

from app.schemas.user import CurrentUserResponse


class UserLoginRequest(BaseModel):
    mobile: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str
    user: CurrentUserResponse

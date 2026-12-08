from datetime import datetime

from pydantic import BaseModel, Field


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class UserOut(BaseModel):
    id: int
    username: str
    is_admin: bool
    is_active: bool


class LoginOut(BaseModel):
    token: str
    expires_at: datetime
    user: UserOut


class UserCreateIn(BaseModel):
    username: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,64}$")
    password: str = Field(min_length=8, max_length=256)
    is_admin: bool = False


class PasswordIn(BaseModel):
    password: str = Field(min_length=8, max_length=256)

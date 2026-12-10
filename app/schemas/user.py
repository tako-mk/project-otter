from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr, field_validator, model_validator

from app.schemas.base import RecordResponse


class UserCreate(BaseModel):
    username: str
    email: str
    password: str
    user_type: Literal["student", "teacher"] = "student"


class UserLogin(BaseModel):
    email: str
    password: str


class UserResponse(RecordResponse):
    username: str
    email: str
    user_type: str



class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    username: str = Field(min_length=1)


class EmailChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    current_password: SecretStr = Field(min_length=1)


class EmailChangeConfirm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: SecretStr = Field(min_length=20, max_length=256)


class PasswordChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: SecretStr = Field(min_length=1)
    new_password: SecretStr = Field(min_length=15)
    confirm_password: SecretStr

    @field_validator("new_password")
    @classmethod
    def validate_password_size(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value().encode("utf-8")) > 72:
            raise ValueError("新しいパスワードは72バイト以内にしてください。")
        return value

    @model_validator(mode="after")
    def passwords_match(self):
        if self.new_password.get_secret_value() != self.confirm_password.get_secret_value():
            raise ValueError("新しいパスワードと確認用パスワードが一致しません。")
        return self

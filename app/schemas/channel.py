from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.base import RecordResponse


class ChannelCreate(BaseModel):
    subject_id: int | None = None
    name: str | None = None
    channel_type: str | None = None


class ChannelResponse(ChannelCreate, RecordResponse):
    pass


class ChannelCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1)
    channel_type: Literal["chat", "assignment", "announcement", "group"]
    member_ids: list[Annotated[int, Field(gt=0, strict=True)]] | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def group_members_required(self):
        if self.channel_type == "group":
            if not self.member_ids:
                raise ValueError("グループチャネルの参加メンバーを1人以上選択してください")
            self.member_ids = sorted(set(self.member_ids))
        elif self.member_ids is not None:
            raise ValueError("参加メンバーの指定はグループチャネルで利用できます")
        return self


class ChannelRenameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)


class ChannelDeleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm_name: str = Field(min_length=1, max_length=1000)


class ChannelMemberOption(BaseModel):
    user_id: int
    username: str
    user_type: str
    automatic: bool


class ChannelMembersResponse(BaseModel):
    channel_id: int
    candidates: list[ChannelMemberOption]
    member_ids: list[int]


class ChannelMembersUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    member_ids: list[Annotated[int, Field(gt=0, strict=True)]] = Field(max_length=100)
    expected_member_ids: list[Annotated[int, Field(gt=0, strict=True)]] = Field(max_length=100)

    @field_validator("member_ids", "expected_member_ids")
    @classmethod
    def unique_ids(cls, value):
        return sorted(set(value))

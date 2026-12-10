from pydantic import BaseModel, ConfigDict, Field

from app.schemas.group import GroupResponse
from app.schemas.group_settings import GroupMemberResponse
from app.schemas.subject import SubjectResponse


class SubjectCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)
    user_ids: list[int] | None = Field(default=None, max_length=2000)


class SubjectRenameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)


class SubjectMembersRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_ids: list[int] = Field(min_length=1, max_length=2000)


class SubjectDeleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm_name: str = Field(min_length=1, max_length=1000)


class SubjectSettingsResponse(BaseModel):
    subject: SubjectResponse
    group: GroupResponse
    group_members: list[GroupMemberResponse]
    member_ids: list[int]

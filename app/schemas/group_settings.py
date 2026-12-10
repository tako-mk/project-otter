from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.group import GroupResponse
from app.schemas.subject import SubjectResponse


class GroupRenameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)


class GroupDeleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm_name: str = Field(min_length=1, max_length=1000)


class GroupMemberSubjectsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject_ids: list[int] = Field(max_length=500)


class GroupMemberResponse(BaseModel):
    user_id: int
    username: str
    user_type: str
    joined_at: datetime
    subject_ids: list[int]


class GroupSettingsResponse(BaseModel):
    group: GroupResponse
    subjects: list[SubjectResponse]
    members: list[GroupMemberResponse]
    active_child_count: int

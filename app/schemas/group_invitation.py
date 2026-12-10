from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.base import RecordResponse
from app.schemas.group import GroupResponse
from app.schemas.subject import SubjectResponse


class GroupInvitationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expires_in_days: int = Field(default=7, ge=1, le=30)
    subject_ids: list[int] | None = Field(default=None, max_length=100)


class InvitationCodeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    code: str = Field(min_length=20, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")


class GroupInvitationResponse(RecordResponse):
    group_id: int
    expires_at: datetime
    revoked_at: datetime | None
    subject_ids: list[int]


class GroupInvitationCreated(GroupInvitationResponse):
    code: str


class GroupInvitationPreview(BaseModel):
    group: GroupResponse
    subjects: list[SubjectResponse]
    ancestor_groups: list[GroupResponse] = Field(default_factory=list)
    expires_at: datetime
    already_member: bool


class GroupJoinResponse(BaseModel):
    group: GroupResponse
    already_member: bool

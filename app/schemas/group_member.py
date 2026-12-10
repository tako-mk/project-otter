from pydantic import BaseModel

from app.schemas.base import RecordResponse


class GroupMemberCreate(BaseModel):
    group_id: int | None = None
    user_id: int | None = None


class GroupMemberResponse(GroupMemberCreate, RecordResponse):
    pass

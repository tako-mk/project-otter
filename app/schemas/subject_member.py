from pydantic import BaseModel

from app.schemas.base import RecordResponse


class SubjectMemberCreate(BaseModel):
    user_id: int | None = None
    subject_id: int | None = None


class SubjectMemberResponse(SubjectMemberCreate, RecordResponse):
    pass

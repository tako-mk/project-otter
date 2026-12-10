from pydantic import BaseModel

from app.schemas.base import RecordResponse


class SubjectCreate(BaseModel):
    group_id: int | None = None
    name: str | None = None


class SubjectResponse(SubjectCreate, RecordResponse):
    pass

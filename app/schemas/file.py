from pydantic import BaseModel

from app.schemas.base import RecordResponse


class FileCreate(BaseModel):
    filename: str | None = None
    path: str | None = None
    uploaded_by: int | None = None
    is_public: bool | None = None
    post_id: int | None = None
    submission_id: int | None = None


class FileResponse(FileCreate, RecordResponse):
    pass


class FileDownloadResponse(BaseModel):
    url: str
    expires_in: int

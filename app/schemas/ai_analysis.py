from pydantic import BaseModel

from app.schemas.base import RecordResponse


class AIAnalysisCreate(BaseModel):
    user_id: int | None = None
    result: str | None = None


class AIAnalysisResponse(AIAnalysisCreate, RecordResponse):
    pass

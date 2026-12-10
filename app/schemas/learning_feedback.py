from datetime import datetime
from pydantic import BaseModel,ConfigDict,Field


class LearningPoint(BaseModel):
    model_config=ConfigDict(extra="forbid")
    title: str=Field(min_length=1,max_length=100)
    detail: str=Field(min_length=1,max_length=1000)
    evidence_ids: list[str]=Field(default_factory=list,max_length=8)


class GeneratedLearningFeedback(BaseModel):
    model_config=ConfigDict(extra="forbid")
    summary: str=Field(min_length=1,max_length=3000)
    strengths: list[LearningPoint]=Field(default_factory=list,max_length=5)
    improvements: list[LearningPoint]=Field(default_factory=list,max_length=5)
    next_actions: list[str]=Field(min_length=1,max_length=6)
    limitations: list[str]=Field(default_factory=list,max_length=6)


class LearningJobResponse(BaseModel):
    id: int
    status: str
    trigger: str | None
    created_at: datetime
    period_start: datetime | None
    period_end: datetime | None
    completed_at: datetime | None
    error_message: str | None
    model_name: str | None
    available: bool=True
    report: dict | None=None


class LearningJobPage(BaseModel):
    items: list[LearningJobResponse]
    next_before_id: int | None=None

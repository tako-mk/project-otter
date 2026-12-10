from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, model_validator


class FeedbackResponse(BaseModel):
    submission_id: int
    notification_through_id: int = 0
    score: int | None = None
    max_points: int | None = None
    comment: str | None = None
    returned_at: datetime | None = None
    reviewer_username: str | None = None


class FeedbackDraftResponse(FeedbackResponse):
    draft_score: int | None = None
    draft_max_points: int | None = None
    assignment_max_points: int | None = None
    draft_comment: str | None = None
    version: int = 0
    updated_at: datetime | None = None


class FeedbackVersionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=0, le=2147483646)


class FeedbackDraftRequest(FeedbackVersionRequest):
    score: int | None = Field(default=None, ge=0, le=100000, strict=True)
    max_points: int | None = Field(default=None, ge=1, le=100000, strict=True)
    comment: str | None = Field(default=None, max_length=10000)

    @model_validator(mode="after")
    def validate_changes(self):
        if not ({"comment", "score"} & self.model_fields_set):
            raise ValueError("点数またはコメントを指定してください")
        return self

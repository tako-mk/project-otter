from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.base import RecordResponse


class SubmissionCreate(BaseModel):
    assignment_id: int | None = None
    student_id: int | None = None
    content: str | None = None


class SubmissionResponse(SubmissionCreate, RecordResponse):
    pass

class SubmissionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    content: str | None = Field(default=None, min_length=1)
    file_ids: list[Annotated[int, Field(gt=0)]] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def validate_submission(self):
        if not self.content and not self.file_ids:
            raise ValueError("本文または添付ファイルが必要です")
        if len(self.file_ids) != len(set(self.file_ids)):
            raise ValueError("file_idsに同じIDを重複して指定できません")
        return self


class AssignmentSubmissionResponse(SubmissionResponse):
    student_username: str | None = None
    is_late: bool | None = Field(
        default=None, description="締切を過ぎた提出はtrue。締切未設定の場合はnull。",
    )


class StudentSubmissionStatus(BaseModel):
    student_id: int
    username: str
    status: Literal["not_submitted", "submitted", "late"]
    grading_status: Literal["ungraded", "graded", "returned"] = "ungraded"
    draft_score: int | None = None
    draft_max_points: int | None = None
    score: int | None = None
    score_max_points: int | None = None
    submission_count: int
    latest_submission: AssignmentSubmissionResponse | None = None


class AssignmentSubmissionStatusResponse(BaseModel):
    assignment_id: int
    total_students: int
    submitted_count: int
    late_count: int
    unsubmitted_count: int
    students: list[StudentSubmissionStatus]

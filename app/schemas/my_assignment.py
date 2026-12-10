from datetime import datetime
from typing import Literal
from pydantic import BaseModel
from app.schemas.assignment import AssignmentResponse


class MyAssignmentItem(AssignmentResponse):
    group_id: int
    group_name: str
    subject_id: int
    subject_name: str | None
    channel_name: str | None
    status: Literal["not_submitted", "submitted", "returned"]
    latest_submission_id: int | None
    submitted_at: datetime | None
    is_late: bool | None
    returned_at: datetime | None
    score: int | None
    score_max_points: int | None


class MyAssignmentSummary(BaseModel):
    total: int = 0
    not_submitted: int = 0
    submitted: int = 0
    returned: int = 0


class MyAssignmentPage(BaseModel):
    items: list[MyAssignmentItem]
    total: int
    offset: int
    limit: int
    summary: MyAssignmentSummary

from datetime import datetime
from pydantic import BaseModel


class ProgressCounts(BaseModel):
    assignments: int
    submitted: int
    unsubmitted: int
    overdue: int
    late_submissions: int
    returned: int
    graded: int
    submission_rate: float | None
    average_score_rate: float | None


class SubjectProgress(ProgressCounts):
    subject_id: int
    subject_name: str | None
    group_name: str


class ProgressAssignment(BaseModel):
    id: int
    title: str | None
    group_id: int
    subject_id: int
    channel_id: int
    subject_name: str | None
    group_name: str
    deadline: datetime | None


class ScoreRecord(ProgressAssignment):
    returned_at: datetime
    score: int
    max_points: int
    score_rate: float


class LearningProgress(BaseModel):
    as_of: datetime
    summary: ProgressCounts
    subjects: list[SubjectProgress]
    scores: list[ScoreRecord]
    scores_total: int
    unsubmitted: list[ProgressAssignment]
    unsubmitted_total: int

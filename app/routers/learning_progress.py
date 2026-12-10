from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Float, and_, case, cast, func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Assignment, Channel, Group, Subject, Submission, SubmissionFeedback, User
from app.schemas.learning_progress import LearningProgress
from app.services.assignments import JAPAN_TIME
from app.services.auth_services import get_current_user
from app.services.membership import member_subject_ids

router = APIRouter(tags=["learning"])


def progress_query(user_id, db, now):
    latest = select(
        Submission.id.label("submission_id"), Submission.assignment_id,
        func.row_number().over(partition_by=Submission.assignment_id,
            order_by=(Submission.created_at.desc(), Submission.id.desc())).label("rank"),
    ).where(Submission.student_id == user_id).subquery()
    # PostgreSQL deadlines are naive Japan time; submission timestamps are UTC-aware.
    if db.get_bind().dialect.name == "sqlite":
        deadline_utc = func.julianday(Assignment.deadline, "-9 hours")
        submitted_utc = func.julianday(Submission.created_at)
    else:
        deadline_utc = func.timezone("Asia/Tokyo", Assignment.deadline)
        submitted_utc = Submission.created_at
    scored = and_(SubmissionFeedback.returned_at.is_not(None),
                  SubmissionFeedback.published_score.is_not(None), SubmissionFeedback.published_max_points > 0)
    return select(
        Assignment.id, Assignment.title, Assignment.deadline, Channel.id.label("channel_id"),
        Subject.id.label("subject_id"), Subject.name.label("subject_name"),
        Group.id.label("group_id"), Group.name.label("group_name"),
        case((Submission.id.is_not(None), 1), else_=0).label("submitted"),
        case((and_(Submission.id.is_(None), Assignment.deadline < now.astimezone(JAPAN_TIME).replace(tzinfo=None)), 1), else_=0).label("overdue"),
        case((and_(Submission.id.is_not(None), submitted_utc > deadline_utc), 1), else_=0).label("late"),
        case((SubmissionFeedback.returned_at.is_not(None), 1), else_=0).label("returned"),
        case((scored, 1), else_=0).label("graded"),
        case((scored, 100.0 * cast(SubmissionFeedback.published_score, Float) / SubmissionFeedback.published_max_points)).label("score_rate"),
        case((scored, SubmissionFeedback.published_score)).label("score"),
        case((scored, SubmissionFeedback.published_max_points)).label("max_points"),
        SubmissionFeedback.returned_at,
    ).join(Channel, Channel.id == Assignment.channel_id).join(Subject, Subject.id == Channel.subject_id).join(Group, Group.id == Subject.group_id).outerjoin(
        latest, and_(latest.c.assignment_id == Assignment.id, latest.c.rank == 1)
    ).outerjoin(Submission, Submission.id == latest.c.submission_id).outerjoin(
        SubmissionFeedback, SubmissionFeedback.submission_id == Submission.id
    ).where(Assignment.deleted_at.is_(None), Channel.deleted_at.is_(None), Subject.deleted_at.is_(None),
            Group.deleted_at.is_(None), Channel.channel_type == "assignment", Subject.id.in_(member_subject_ids(user_id)))


def count_columns(rows):
    return [func.count().label("assignments"), *[
        func.coalesce(func.sum(getattr(rows.c, field)), 0).label(field)
        for field in ("submitted", "overdue", "late", "returned", "graded")
    ], func.avg(rows.c.score_rate).label("average_score_rate")]


def counts(row):
    result = dict(row)
    result["late_submissions"] = result.pop("late")
    result["unsubmitted"] = result["assignments"] - result["submitted"]
    result["submission_rate"] = round(100 * result["submitted"] / result["assignments"], 1) if result["assignments"] else None
    if result["average_score_rate"] is not None:
        result["average_score_rate"] = round(result["average_score_rate"], 1)
    return result


@router.get("/me/learning-progress", response_model=LearningProgress)
def learning_progress(
    db: Annotated[Session, Depends(get_db)], current_user: Annotated[User, Depends(get_current_user)],
    subject_id: Annotated[int | None, Query(gt=0)] = None,
):
    if current_user.user_type != "student":
        raise HTTPException(403, "学習状況は生徒アカウントで利用できます")
    now = datetime.now(timezone.utc)
    rows = progress_query(current_user.id, db, now).subquery()
    subjects = [counts(row) for row in db.execute(select(
        rows.c.subject_id, rows.c.subject_name, rows.c.group_name, *count_columns(rows)
    ).group_by(rows.c.subject_id, rows.c.subject_name, rows.c.group_name).order_by(rows.c.group_name, rows.c.subject_name, rows.c.subject_id)).mappings()]
    if subject_id is not None:
        if not any(item["subject_id"] == subject_id for item in subjects):
            raise HTTPException(404, "対象の課題が見つかりません")
        rows = select(rows).where(rows.c.subject_id == subject_id).subquery()
    summary = counts(db.execute(select(*count_columns(rows))).mappings().one())
    fields = [getattr(rows.c, field) for field in ("id", "title", "group_id", "subject_id", "channel_id", "subject_name", "group_name", "deadline")]
    scores = [dict(row) for row in db.execute(select(*fields, rows.c.returned_at, rows.c.score, rows.c.max_points, rows.c.score_rate)
        .where(rows.c.graded == 1).order_by(rows.c.returned_at.desc(), rows.c.id.desc()).limit(30)).mappings()]
    # Chronological return order; each assignment contributes its latest submission only.
    scores.reverse()
    for record in scores:
        record["score_rate"] = round(record["score_rate"], 1)
    missing = [dict(row) for row in db.execute(select(*fields).where(rows.c.submitted == 0)
        .order_by(rows.c.deadline.asc().nulls_last(), rows.c.id.desc()).limit(20)).mappings()]
    return dict(as_of=now, summary=summary, subjects=subjects, scores=scores, scores_total=summary["graded"],
                unsubmitted=missing, unsubmitted_total=summary["unsubmitted"])

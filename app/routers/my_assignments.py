from typing import Annotated, Literal
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import Assignment, Channel, Group, Subject, Submission, SubmissionFeedback, User
from app.schemas.assignment import AssignmentResponse
from app.schemas.my_assignment import MyAssignmentItem, MyAssignmentPage, MyAssignmentSummary
from app.services.assignments import submission_response
from app.services.auth_services import get_current_user
from app.services.membership import member_subject_ids

router = APIRouter(tags=["assignments"])


@router.get("/me/assignments", response_model=MyAssignmentPage)
def my_assignments(
    db: Annotated[Session, Depends(get_db)], current_user: Annotated[User, Depends(get_current_user)],
    status: Literal["all", "not_submitted", "submitted", "returned"] = "all",
    sort: Literal["deadline", "newest"] = "deadline",
    q: Annotated[str, Query(max_length=200)] = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0, le=2147483647)] = 0,
):
    if current_user.user_type != "student":
        raise HTTPException(403, "自分の課題一覧は生徒アカウントで利用できます")
    ranked = select(
        Submission.id.label("submission_id"), Submission.assignment_id,
        func.row_number().over(partition_by=Submission.assignment_id, order_by=(Submission.created_at.desc(), Submission.id.desc())).label("latest_rank"),
    ).where(Submission.student_id == current_user.id).subquery()
    state = case((Submission.id.is_(None), "not_submitted"), (SubmissionFeedback.returned_at.is_not(None), "returned"), else_="submitted")
    query = (
        select(Assignment, Channel, Subject, Group, Submission, SubmissionFeedback, state.label("student_status"))
        .join(Channel, Channel.id == Assignment.channel_id)
        .join(Subject, Subject.id == Channel.subject_id).join(Group, Group.id == Subject.group_id)
        .outerjoin(ranked, and_(ranked.c.assignment_id == Assignment.id, ranked.c.latest_rank == 1))
        .outerjoin(Submission, Submission.id == ranked.c.submission_id)
        .outerjoin(SubmissionFeedback, SubmissionFeedback.submission_id == Submission.id)
        .where(Assignment.deleted_at.is_(None), Channel.deleted_at.is_(None), Subject.deleted_at.is_(None), Group.deleted_at.is_(None),
               Channel.channel_type == "assignment", Subject.id.in_(member_subject_ids(current_user.id)))
    )
    summary_query = query.with_only_columns(Assignment.id, state.label("student_status")).subquery()
    counts = dict(db.execute(select(summary_query.c.student_status, func.count()).group_by(summary_query.c.student_status)).all())
    summary = MyAssignmentSummary(total=sum(counts.values()), **counts)
    if status != "all":
        query = query.where(state == status)
    term = q.strip()
    if term:
        query = query.where(or_(*[column.contains(term, autoescape=True) for column in (Assignment.title, Group.name, Subject.name, Channel.name)]))
    total = db.scalar(select(func.count()).select_from(query.with_only_columns(Assignment.id).subquery()))
    order = (Assignment.deadline.asc().nulls_last(), Assignment.id.desc()) if sort == "deadline" else (Assignment.created_at.desc(), Assignment.id.desc())
    rows = db.execute(query.order_by(*order).limit(limit).offset(offset)).all()
    items = []
    for assignment, channel, subject, group, submission, feedback, student_status in rows:
        items.append(MyAssignmentItem(
            **AssignmentResponse.model_validate(assignment).model_dump(),
            group_id=group.id, group_name=group.name, subject_id=subject.id, subject_name=subject.name, channel_name=channel.name,
            status=student_status, latest_submission_id=submission.id if submission else None,
            submitted_at=submission.created_at if submission else None,
            is_late=submission_response(submission, assignment).is_late if submission else None,
            returned_at=feedback.returned_at if feedback else None,
            score=feedback.published_score if feedback and feedback.returned_at else None,
            score_max_points=feedback.published_max_points if feedback and feedback.returned_at else None,
        ))
    return MyAssignmentPage(items=items, total=total, offset=offset, limit=limit, summary=summary)

from datetime import timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.models import Assignment, Channel, Group, GroupMember, Subject, SubjectMember, Submission, SubmissionFeedback, User
from app.schemas.submission import AssignmentSubmissionResponse, AssignmentSubmissionStatusResponse, StudentSubmissionStatus
from app.services.grading import grading_status
from app.services.membership import get_member_channel

JAPAN_TIME = timezone(timedelta(hours=9))


def get_member_assignment(db: Session, user_id: int, assignment_id: int) -> Assignment:
    assignment = db.get(Assignment, assignment_id)
    if assignment is None or assignment.channel_id is None or assignment.deleted_at is not None:
        raise HTTPException(status_code=404, detail="課題が見つかりません")

    get_member_channel(db, user_id, assignment.channel_id)
    return assignment


def submission_response(
    submission: Submission, assignment: Assignment, student_username: str | None = None,
) -> AssignmentSubmissionResponse:
    response = AssignmentSubmissionResponse.model_validate(submission)
    response.student_username = student_username
    if assignment.deadline is not None:
        deadline = assignment.deadline.replace(tzinfo=JAPAN_TIME)
        response.is_late = submission.created_at > deadline
    return response


def lock_member_assignment(db: Session, user: User, assignment_id: int) -> Assignment:
    assignment = db.get(Assignment, assignment_id)
    if assignment is None or assignment.channel_id is None or assignment.deleted_at is not None:
        raise HTTPException(status_code=404, detail="課題が見つかりません")
    group_id = db.scalar(select(Subject.group_id).join(Channel, Channel.subject_id == Subject.id).where(Channel.id == assignment.channel_id))
    if group_id is None:
        raise HTTPException(status_code=404, detail="課題のグループが見つかりません")
    db.execute(select(Group.id).where(Group.id == group_id).with_for_update()).first()
    assignment = db.scalar(select(Assignment).where(
        Assignment.id == assignment_id, Assignment.deleted_at.is_(None),
    ).with_for_update().execution_options(populate_existing=True))
    if assignment is None:
        raise HTTPException(status_code=404, detail="課題が見つかりません")
    get_member_channel(db, user.id, assignment.channel_id)
    return assignment


def managed_assignment(db: Session, user: User, assignment_id: int) -> Assignment:
    if user.user_type != "teacher":
        raise HTTPException(status_code=403, detail="課題の編集・削除には教員権限が必要です")
    assignment = lock_member_assignment(db, user, assignment_id)
    channel = db.get(Channel, assignment.channel_id)
    if channel.channel_type != "assignment":
        raise HTTPException(status_code=409, detail="課題チャネルの課題のみ編集・削除できます")
    return assignment


def assignment_submission_status(db: Session, assignment: Assignment) -> AssignmentSubmissionStatusResponse:
    channel = db.get(Channel, assignment.channel_id)
    subject = db.get(Subject, channel.subject_id)
    ranked = select(
        Submission.id.label("submission_id"), Submission.student_id,
        func.row_number().over(partition_by=Submission.student_id, order_by=(Submission.created_at.desc(), Submission.id.desc())).label("latest_rank"),
        func.count().over(partition_by=Submission.student_id).label("submission_count"),
    ).where(Submission.assignment_id == assignment.id).subquery()
    rows = db.execute(
        select(User, Submission, ranked.c.submission_count, SubmissionFeedback)
        .outerjoin(ranked, and_(ranked.c.student_id == User.id, ranked.c.latest_rank == 1))
        .outerjoin(Submission, Submission.id == ranked.c.submission_id)
        .outerjoin(SubmissionFeedback, SubmissionFeedback.submission_id == Submission.id)
        .where(
            User.user_type == "student",
            User.id.in_(select(SubjectMember.user_id).where(SubjectMember.subject_id == subject.id)),
            User.id.in_(select(GroupMember.user_id).where(GroupMember.group_id == subject.group_id)),
        ).order_by(User.id)
    ).all()
    students = []
    for user, latest, count, feedback in rows:
        response = submission_response(latest, assignment, user.username) if latest else None
        state = "not_submitted" if response is None else "late" if response.is_late else "submitted"
        students.append(StudentSubmissionStatus(
            student_id=user.id, username=user.username, status=state,
            grading_status=grading_status(feedback), draft_score=feedback.draft_score if feedback else None,
            draft_max_points=feedback.draft_max_points if feedback else None, score=feedback.published_score if feedback else None,
            score_max_points=feedback.published_max_points if feedback else None,
            submission_count=count or 0, latest_submission=response,
        ))
    return AssignmentSubmissionStatusResponse(
        assignment_id=assignment.id, total_students=len(students),
        submitted_count=sum(student.status != "not_submitted" for student in students),
        late_count=sum(student.status == "late" for student in students),
        unsubmitted_count=sum(student.status == "not_submitted" for student in students), students=students,
    )

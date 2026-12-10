from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Assignment, Channel, Submission, SubmissionFeedback, User
from app.schemas.assignment import AssignmentCreateRequest, AssignmentDeleteRequest, AssignmentResponse, AssignmentUpdateRequest
from app.schemas.submission import AssignmentSubmissionResponse, AssignmentSubmissionStatusResponse, SubmissionCreateRequest
from app.services.assignments import assignment_submission_status, get_member_assignment, lock_member_assignment, managed_assignment, submission_response
from app.services.auth_services import get_current_user
from app.services.channels import managed_channel
from app.services.files import attach_submission_files
from app.services.notifications import notify_channel
from app.services.membership import get_member_channel

router = APIRouter(tags=["assignments"])

DBSession = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]


@router.get("/channels/{channel_id}/assignments", response_model=list[AssignmentResponse])
def list_assignments(channel_id: int, db: DBSession, current_user: CurrentUser):
    channel = get_member_channel(db, current_user.id, channel_id)
    assignments = select(Assignment).where(Assignment.channel_id == channel.id, Assignment.deleted_at.is_(None))
    return db.scalars(assignments.order_by(Assignment.id.desc())).all()


@router.post(
    "/channels/{channel_id}/assignments",
    response_model=AssignmentResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_assignment(
    channel_id: int,
    payload: AssignmentCreateRequest,
    db: DBSession,
    current_user: CurrentUser,
):
    channel = managed_channel(db, current_user, channel_id)
    if channel.channel_type != "assignment":
        raise HTTPException(status_code=409, detail="課題チャンネルにのみ課題を作成できます")

    assignment = Assignment(channel_id=channel.id, **payload.model_dump())
    db.add(assignment)
    db.flush()
    response = AssignmentResponse.model_validate(assignment)
    notify_channel(db, channel, current_user.id, "assignment_created", assignment_id=assignment.id)
    db.commit()
    return response


@router.get("/assignments/{assignment_id}", response_model=AssignmentResponse)
def get_assignment(assignment_id: int, db: DBSession, current_user: CurrentUser):
    return get_member_assignment(db, current_user.id, assignment_id)


@router.post(
    "/assignments/{assignment_id}/submissions",
    response_model=AssignmentSubmissionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_submission(
    assignment_id: int,
    payload: SubmissionCreateRequest,
    db: DBSession,
    current_user: CurrentUser,
):
    assignment = lock_member_assignment(db, current_user, assignment_id)
    if current_user.user_type != "student":
        raise HTTPException(status_code=403, detail="課題の提出には生徒権限が必要です")

    submission = Submission(
        assignment_id=assignment.id,
        student_id=current_user.id,
        content=payload.content,
    )
    db.add(submission)
    db.flush()
    attach_submission_files(db, current_user, submission, payload.file_ids)
    db.flush()
    response = submission_response(submission, assignment, current_user.username)
    db.commit()
    return response


@router.get(
    "/assignments/{assignment_id}/submissions/me",
    response_model=list[AssignmentSubmissionResponse],
)
def list_my_submissions(assignment_id: int, db: DBSession, current_user: CurrentUser):
    assignment = get_member_assignment(db, current_user.id, assignment_id)
    submissions = select(Submission).where(
        Submission.assignment_id == assignment.id,
        Submission.student_id == current_user.id,
    )
    rows = db.scalars(
        submissions.order_by(Submission.created_at.desc(), Submission.id.desc())
    ).all()
    return [submission_response(row, assignment, current_user.username) for row in rows]


@router.get(
    "/assignments/{assignment_id}/submissions",
    response_model=list[AssignmentSubmissionResponse],
)
def list_submissions(assignment_id: int, db: DBSession, current_user: CurrentUser):
    assignment = get_member_assignment(db, current_user.id, assignment_id)
    if current_user.user_type != "teacher":
        raise HTTPException(status_code=403, detail="提出一覧の閲覧には教員権限が必要です")

    submissions = (
        select(Submission, User.username)
        .outerjoin(User, User.id == Submission.student_id)
        .where(Submission.assignment_id == assignment.id)
        .order_by(Submission.created_at.desc(), Submission.id.desc())
    )
    return [
        submission_response(row, assignment, username)
        for row, username in db.execute(submissions)
    ]


@router.patch("/assignments/{assignment_id}", response_model=AssignmentResponse)
def update_assignment(assignment_id: int, payload: AssignmentUpdateRequest, db: DBSession, current_user: CurrentUser):
    assignment = managed_assignment(db, current_user, assignment_id)
    if "max_points" in payload.model_fields_set and payload.max_points != assignment.max_points:
        scores = select(SubmissionFeedback.submission_id).join(Submission, Submission.id == SubmissionFeedback.submission_id).where(Submission.assignment_id == assignment.id)
        condition = or_(SubmissionFeedback.draft_score.is_not(None), SubmissionFeedback.published_score.is_not(None)) if payload.max_points is None else or_(SubmissionFeedback.draft_score > payload.max_points, SubmissionFeedback.published_score > payload.max_points)
        if db.scalar(scores.where(condition).limit(1)) is not None:
            raise HTTPException(409, detail="保存済みの点数が範囲外になるため、満点を変更・解除できません")
    previous_deadline = assignment.deadline
    for name, value in payload.model_dump(exclude_unset=True).items():
        setattr(assignment, name, value)
    db.flush()
    response = AssignmentResponse.model_validate(assignment)
    if previous_deadline != assignment.deadline:
        notify_channel(db, db.get(Channel, assignment.channel_id), current_user.id, "deadline_changed", assignment_id=assignment.id)
    db.commit()
    return response


@router.delete("/assignments/{assignment_id}", status_code=204)
def delete_assignment(assignment_id: int, payload: AssignmentDeleteRequest, db: DBSession, current_user: CurrentUser):
    assignment = managed_assignment(db, current_user, assignment_id)
    if payload.confirm_title != assignment.title:
        raise HTTPException(status_code=422, detail="確認用の課題タイトルが一致しません")
    assignment.deleted_at = datetime.now(timezone.utc)
    db.commit()


@router.get("/assignments/{assignment_id}/submission-status", response_model=AssignmentSubmissionStatusResponse)
def get_submission_status(assignment_id: int, db: DBSession, current_user: CurrentUser):
    assignment = get_member_assignment(db, current_user.id, assignment_id)
    if current_user.user_type != "teacher":
        raise HTTPException(status_code=403, detail="提出状況の閲覧には教員権限が必要です")
    return assignment_submission_status(db, assignment)

from datetime import datetime, timezone
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import Channel, GroupMember, Notification, Submission, SubmissionFeedback, Subject, SubjectMember, User
from app.schemas.notification import ReadThroughRequest
from app.schemas.feedback import FeedbackDraftRequest, FeedbackDraftResponse, FeedbackResponse, FeedbackVersionRequest
from app.services.assignments import get_member_assignment, managed_assignment
from app.services.auth_services import get_current_user

router = APIRouter(tags=["feedback"])
DBSession = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]


def target(db, user, submission_id, *, manage=False):
    submission = db.get(Submission, submission_id)
    if submission is None or submission.assignment_id is None:
        raise HTTPException(404, "提出が見つかりません")
    if manage:
        assignment = managed_assignment(db, user, submission.assignment_id)
        submission = db.scalar(select(Submission).where(Submission.id == submission_id).with_for_update().execution_options(populate_existing=True))
    else:
        assignment = get_member_assignment(db, user.id, submission.assignment_id)
        if user.user_type != "teacher" and submission.student_id != user.id:
            raise HTTPException(403, "他の生徒のフィードバックは閲覧できません")
    return submission, assignment


def response(db, submission_id, feedback, *, draft=False, assignment=None):
    reviewer = db.get(User, feedback.returned_by) if feedback and feedback.returned_by else None
    values = dict(submission_id=submission_id, score=feedback.published_score if feedback else None,
                  max_points=feedback.published_max_points if feedback else None, comment=feedback.published_comment if feedback else None,
                  returned_at=feedback.returned_at if feedback else None, reviewer_username=reviewer.username if reviewer else None)
    if draft:
        return FeedbackDraftResponse(**values, draft_score=feedback.draft_score if feedback else None,
                                     draft_max_points=feedback.draft_max_points if feedback else None,
                                     assignment_max_points=assignment.max_points if assignment else None, draft_comment=feedback.draft_comment if feedback else None,
                                     version=feedback.version if feedback else 0, updated_at=feedback.updated_at if feedback else None)
    return FeedbackResponse(**values)


def current_feedback(db, submission_id, version):
    feedback = db.scalar(select(SubmissionFeedback).where(SubmissionFeedback.submission_id == submission_id).with_for_update().execution_options(populate_existing=True))
    if (feedback.version if feedback else 0) != version:
        raise HTTPException(409, "別の画面で更新されています。入力内容を控えてから再読み込みしてください。")
    return feedback


@router.get("/submissions/{submission_id}/feedback", response_model=FeedbackResponse)
def get_feedback(submission_id: int, db: DBSession, current_user: CurrentUser):
    target(db, current_user, submission_id)
    through_id = db.scalar(select(func.max(Notification.id)).where(Notification.user_id == current_user.id,
        Notification.submission_id == submission_id, Notification.kind == "feedback_returned")) or 0
    result = response(db, submission_id, db.get(SubmissionFeedback, submission_id))
    result.notification_through_id = through_id
    return result


@router.get("/submissions/{submission_id}/feedback/draft", response_model=FeedbackDraftResponse)
def get_draft(submission_id: int, db: DBSession, current_user: CurrentUser):
    if current_user.user_type != "teacher":
        raise HTTPException(403, "下書きの閲覧には教員権限が必要です")
    _, assignment = target(db, current_user, submission_id)
    return response(db, submission_id, db.get(SubmissionFeedback, submission_id), draft=True, assignment=assignment)


@router.put("/submissions/{submission_id}/feedback/draft", response_model=FeedbackDraftResponse)
def save_draft(submission_id: int, payload: FeedbackDraftRequest, db: DBSession, current_user: CurrentUser):
    _, assignment = target(db, current_user, submission_id, manage=True)
    feedback = current_feedback(db, submission_id, payload.version)
    if feedback is None:
        feedback = SubmissionFeedback(submission_id=submission_id, version=0)
        db.add(feedback)
    if "score" in payload.model_fields_set:
        if "max_points" not in payload.model_fields_set or payload.max_points != assignment.max_points:
            raise HTTPException(409, "満点の設定が変わっています。入力内容を控えてから更新してください。")
        feedback.draft_score = payload.score
    if feedback.draft_score is not None and (assignment.max_points is None or feedback.draft_score > assignment.max_points):
        raise HTTPException(422, "点数は0点から課題の満点までで入力してください")
    feedback.draft_max_points = assignment.max_points if feedback.draft_score is not None else None
    if "comment" in payload.model_fields_set:
        feedback.draft_comment = (payload.comment or "").strip() or None
    feedback.updated_at = datetime.now(timezone.utc)
    feedback.updated_by = current_user.id
    feedback.version += 1
    db.flush()
    result = response(db, submission_id, feedback, draft=True, assignment=assignment)
    db.commit()
    return result


@router.post("/submissions/{submission_id}/feedback/return", response_model=FeedbackDraftResponse)
def return_feedback(submission_id: int, payload: FeedbackVersionRequest, db: DBSession, current_user: CurrentUser):
    submission, assignment = target(db, current_user, submission_id, manage=True)
    feedback = current_feedback(db, submission_id, payload.version)
    if feedback is None or (not feedback.draft_comment and feedback.draft_score is None):
        raise HTTPException(422, "点数またはコメントの下書きを保存してから返却してください")
    if feedback.draft_score is not None and (feedback.draft_max_points != assignment.max_points or assignment.max_points is None or feedback.draft_score > assignment.max_points):
        raise HTTPException(409, "満点の設定が変わっています。下書きを確認・保存してから返却してください。")
    if feedback.returned_at is not None and (feedback.published_comment, feedback.published_score, feedback.published_max_points) == (feedback.draft_comment, feedback.draft_score, feedback.draft_max_points):
        raise HTTPException(409, "この評価は返却済みです")
    channel = db.get(Channel, assignment.channel_id)
    subject = db.get(Subject, channel.subject_id)
    recipient = db.scalar(select(User.id).where(
        User.id == submission.student_id, User.user_type == "student",
        User.id.in_(select(GroupMember.user_id).where(GroupMember.group_id == subject.group_id)),
        User.id.in_(select(SubjectMember.user_id).where(SubjectMember.subject_id == subject.id)),
    ))
    if recipient is None:
        raise HTTPException(409, "提出者は現在この教科の生徒ではないため返却できません")
    feedback.published_score = feedback.draft_score
    feedback.published_max_points = feedback.draft_max_points
    feedback.published_comment = feedback.draft_comment
    feedback.returned_at = feedback.updated_at = datetime.now(timezone.utc)
    feedback.returned_by = feedback.updated_by = current_user.id
    feedback.version += 1
    db.add(Notification(user_id=recipient, actor_id=current_user.id, channel_id=channel.id,
                        assignment_id=assignment.id, submission_id=submission.id, kind="feedback_returned"))
    db.flush()
    result = response(db, submission_id, feedback, draft=True, assignment=assignment)
    db.commit()
    return result


@router.post("/submissions/{submission_id}/feedback/read", status_code=204)
def read_feedback(submission_id: int, payload: ReadThroughRequest, db: DBSession, current_user: CurrentUser):
    submission, _ = target(db, current_user, submission_id)
    if submission.student_id != current_user.id:
        raise HTTPException(403, "自分のフィードバックのみ既読にできます")
    db.execute(update(Notification).where(
        Notification.user_id == current_user.id, Notification.submission_id == submission_id,
        Notification.kind == "feedback_returned", Notification.id <= payload.through_id, Notification.read_at.is_(None),
    ).values(read_at=datetime.now(timezone.utc)).execution_options(synchronize_session=False))
    db.commit()

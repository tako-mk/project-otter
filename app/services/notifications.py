from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.models import Assignment, Channel, ChannelMember, Group, GroupMember, Notification, Post, Subject, SubjectMember, Submission, SubmissionFeedback, User
from app.services.membership import visible_channel_ids


def notify_channel(db: Session, channel: Channel, actor_id: int, kind: str, *, post_id: int | None = None, assignment_id: int | None = None):
    subject = db.get(Subject, channel.subject_id)
    if subject is None or subject.deleted_at is not None:
        return
    group = db.get(Group, subject.group_id)
    if group is None or group.deleted_at is not None or channel.deleted_at is not None:
        return
    enrolled = User.id.in_(select(SubjectMember.user_id).where(SubjectMember.subject_id == subject.id))
    audience = or_(User.id.in_(select(ChannelMember.user_id).where(ChannelMember.channel_id == channel.id)),
                   and_(User.user_type == "teacher", enrolled)) if channel.channel_type == "group" else enrolled
    recipients = db.scalars(select(User.id).where(
        User.id != actor_id,
        enrolled, audience,
        User.id.in_(select(GroupMember.user_id).where(GroupMember.group_id == group.id)),
    )).all()
    db.add_all([Notification(user_id=user_id, actor_id=actor_id, channel_id=channel.id, kind=kind, post_id=post_id, assignment_id=assignment_id) for user_id in recipients])


def visible_notifications(user_id: int):
    return (
        select(Notification).join(Channel, Channel.id == Notification.channel_id)
        .join(Subject, Subject.id == Channel.subject_id).join(Group, Group.id == Subject.group_id)
        .outerjoin(Post, Post.id == Notification.post_id)
        .outerjoin(Assignment, Assignment.id == Notification.assignment_id)
        .outerjoin(Submission, Submission.id == Notification.submission_id)
        .outerjoin(SubmissionFeedback, SubmissionFeedback.submission_id == Submission.id)
        .where(
            Notification.user_id == user_id,
            Channel.deleted_at.is_(None), Subject.deleted_at.is_(None), Group.deleted_at.is_(None),
            Channel.id.in_(visible_channel_ids(user_id)),
            or_(
                and_(Notification.kind == "post_created", Post.id.is_not(None), Post.deleted_at.is_(None), Post.channel_id == Channel.id),
                and_(Notification.kind == "feedback_returned", Assignment.deleted_at.is_(None), Assignment.channel_id == Channel.id,
                     Submission.assignment_id == Assignment.id, Submission.student_id == user_id, SubmissionFeedback.returned_at.is_not(None)),
                and_(Notification.kind.in_(["assignment_created", "deadline_changed"]), Assignment.id.is_not(None), Assignment.deleted_at.is_(None), Assignment.channel_id == Channel.id),
            ),
        )
    )

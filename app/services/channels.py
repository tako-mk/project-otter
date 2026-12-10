from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Channel, ChannelMember, GroupMember, Subject, SubjectMember, User
from app.schemas.channel import ChannelMemberOption, ChannelMembersResponse
from app.services.membership import get_member_channel
from app.services.subjects import managed_subject


def managed_channel(db: Session, user: User, channel_id: int) -> Channel:
    channel = db.get(Channel, channel_id)
    if channel is None or channel.subject_id is None or channel.deleted_at is not None:
        raise HTTPException(status_code=404, detail="チャネルが見つかりません")
    # Match subject and group management lock order; membership is checked after locks.
    managed_subject(db, user, channel.subject_id)
    channel = db.scalar(select(Channel).where(
        Channel.id == channel_id, Channel.deleted_at.is_(None),
    ).with_for_update().execution_options(populate_existing=True))
    if channel is None:
        raise HTTPException(status_code=404, detail="チャネルが見つかりません")
    return get_member_channel(db, user.id, channel_id)


def eligible_channel_members(db: Session, subject: Subject):
    return db.scalars(select(User).where(
        User.id.in_(select(GroupMember.user_id).where(GroupMember.group_id == subject.group_id)),
        User.id.in_(select(SubjectMember.user_id).where(SubjectMember.subject_id == subject.id)),
        User.user_type.in_(["student", "teacher"]),
    ).order_by(User.user_type, User.username, User.id)).all()


def validate_channel_members(db: Session, subject: Subject, user_ids: list[int]):
    selected = set(user_ids)
    allowed = {user.id for user in eligible_channel_members(db, subject)}
    if not selected.issubset(allowed):
        raise HTTPException(422, "参加メンバーはこの教科に参加しているクラスの教員・生徒から選択してください")
    return selected


def group_channel_members(db: Session, channel: Channel) -> ChannelMembersResponse:
    if channel.channel_type != "group":
        raise HTTPException(409, "メンバー管理はグループチャネルで利用できます")
    subject = db.get(Subject, channel.subject_id)
    members = eligible_channel_members(db, subject)
    explicit = db.scalars(select(ChannelMember.user_id).where(ChannelMember.channel_id == channel.id).order_by(ChannelMember.user_id)).all()
    return ChannelMembersResponse(channel_id=channel.id, member_ids=explicit,
        candidates=[ChannelMemberOption(user_id=user.id, username=user.username,
            user_type=user.user_type, automatic=user.user_type == "teacher") for user in members])

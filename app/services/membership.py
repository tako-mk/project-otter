from fastapi import HTTPException
from sqlalchemy import select, and_, or_
from sqlalchemy.orm import Session

from app.models import Channel, ChannelMember, Group, GroupMember, Subject, SubjectMember, User


def member_group_ids(user_id: int):
    return (
        select(GroupMember.group_id).join(Group, Group.id == GroupMember.group_id)
        .where(GroupMember.user_id == user_id, Group.deleted_at.is_(None))
    )


def member_subject_ids(user_id: int):
    return (
        select(SubjectMember.subject_id)
        .join(Subject, Subject.id == SubjectMember.subject_id)
        .where(
            SubjectMember.user_id == user_id,
            Subject.deleted_at.is_(None),
            Subject.group_id.in_(member_group_ids(user_id)),
        )
    )


def visible_channel_ids(user_id: int):
    selected = select(ChannelMember.channel_id).where(ChannelMember.user_id == user_id)
    teacher = select(User.id).where(User.id == user_id, User.user_type == "teacher").correlate(None).exists()
    return select(Channel.id).join(Subject, Subject.id == Channel.subject_id).where(
        Channel.deleted_at.is_(None), Subject.deleted_at.is_(None), Subject.id.in_(member_subject_ids(user_id)),
        or_(Channel.channel_type != "group", Channel.channel_type.is_(None), teacher, Channel.id.in_(selected)),
    ).correlate(None)


def get_member_group(db: Session, user_id: int, group_id: int) -> Group:
    group = db.get(Group, group_id)
    if group is None or group.deleted_at is not None:
        raise HTTPException(status_code=404, detail="グループが見つかりません")

    membership = member_group_ids(user_id).where(GroupMember.group_id == group.id)
    if not db.scalar(select(membership.exists())):
        raise HTTPException(status_code=403, detail="グループに所属していません")
    return group


def get_member_subject(db: Session, user_id: int, subject_id: int) -> Subject:
    subject = db.get(Subject, subject_id)
    if subject is None or subject.deleted_at is not None:
        raise HTTPException(status_code=404, detail="教科が見つかりません")

    membership = member_subject_ids(user_id).where(SubjectMember.subject_id == subject.id)
    if not db.scalar(select(membership.exists())):
        raise HTTPException(status_code=403, detail="教科とそのグループへの所属が必要です")
    return subject


def get_member_channel(db: Session, user_id: int, channel_id: int) -> Channel:
    channel = db.get(Channel, channel_id)
    if channel is None or channel.subject_id is None or channel.deleted_at is not None:
        raise HTTPException(status_code=404, detail="チャンネルが見つかりません")

    get_member_subject(db, user_id, channel.subject_id)
    if channel.channel_type == "group" and not db.scalar(select(visible_channel_ids(user_id).where(Channel.id == channel_id).exists())):
        raise HTTPException(403, "このグループチャネルの参加メンバーではありません")
    return channel


def lock_member_channel(db: Session, user_id: int, channel_id: int) -> Channel:
    group_id = db.scalar(select(Subject.group_id).join(Channel, Channel.subject_id == Subject.id).where(Channel.id == channel_id))
    if group_id is None:
        raise HTTPException(status_code=404, detail="チャネルが見つかりません")
    db.execute(select(Group.id).where(Group.id == group_id).with_for_update()).first()
    db.execute(select(Channel).where(Channel.id == channel_id).execution_options(populate_existing=True)).scalar_one_or_none()
    return get_member_channel(db, user_id, channel_id)

from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, aliased

from app.database import get_db
from app.models import Assignment, Channel, Group, Notification, Post, Subject, User
from app.schemas.notification import ChannelReadState, ChannelUnreadResponse, NotificationPage, NotificationResponse, NotificationSummary, ReadThroughRequest
from app.services.auth_services import get_current_user
from app.services.membership import get_member_channel
from app.services.notifications import visible_notifications

router = APIRouter(tags=["notifications"])
DBSession = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]


def visible_ids(user_id: int):
    return visible_notifications(user_id).with_only_columns(Notification.id)


@router.get("/notifications/summary", response_model=NotificationSummary)
def notification_summary(db: DBSession, current_user: CurrentUser):
    rows = db.execute(select(
        Notification.channel_id, func.max(Notification.id), func.count().filter(Notification.read_at.is_(None)),
    ).where(Notification.id.in_(visible_ids(current_user.id))).group_by(Notification.channel_id).order_by(Notification.channel_id)).all()
    return NotificationSummary(
        unread_count=sum(row[2] for row in rows), latest_id=max((row[1] for row in rows), default=0),
        channels=[ChannelUnreadResponse(channel_id=channel_id, latest_id=latest_id, unread_count=count) for channel_id, latest_id, count in rows],
    )


@router.get("/notifications", response_model=NotificationPage)
def list_notifications(
    db: DBSession, current_user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    before_id: Annotated[int | None, Query(gt=0, le=9223372036854775807)] = None,
    unread_only: bool = False,
):
    actor = aliased(User)
    query = visible_notifications(current_user.id).add_columns(actor.username, Group, Subject, Channel, Post.content, Assignment.title).outerjoin(actor, actor.id == Notification.actor_id)
    if before_id is not None:
        query = query.where(Notification.id < before_id)
    if unread_only:
        query = query.where(Notification.read_at.is_(None))
    rows = db.execute(query.order_by(Notification.id.desc()).limit(limit + 1)).all()
    items = [NotificationResponse(
        id=row.id, kind=row.kind, created_at=row.created_at, read_at=row.read_at, actor_username=username,
        group_id=group.id, group_name=group.name, subject_id=subject.id, subject_name=subject.name,
        channel_id=channel.id, channel_name=channel.name, channel_type=channel.channel_type,
        post_id=row.post_id, assignment_id=row.assignment_id, submission_id=row.submission_id,
        title=(content or "（本文なし）")[:120] if row.kind == "post_created" else title or "タイトル未設定",
    ) for row, username, group, subject, channel, content, title in rows[:limit]]
    return NotificationPage(items=items, next_before_id=items[-1].id if len(rows) > limit else None)


@router.post("/notifications/read", status_code=204)
def read_all_notifications(payload: ReadThroughRequest, db: DBSession, current_user: CurrentUser):
    db.execute(update(Notification).where(
        Notification.id.in_(visible_ids(current_user.id)), Notification.id <= payload.through_id,
        Notification.user_id == current_user.id, Notification.read_at.is_(None),
    ).values(read_at=datetime.now(timezone.utc)).execution_options(synchronize_session=False))
    db.commit()


@router.patch("/notifications/{notification_id}/read", status_code=204)
def read_notification(notification_id: int, db: DBSession, current_user: CurrentUser):
    if db.scalar(visible_ids(current_user.id).where(Notification.id == notification_id)) is None:
        raise HTTPException(status_code=404, detail="通知が見つかりません")
    db.execute(update(Notification).where(Notification.id == notification_id, Notification.user_id == current_user.id, Notification.read_at.is_(None)).values(read_at=datetime.now(timezone.utc)))
    db.commit()


@router.get("/channels/{channel_id}/read-state", response_model=ChannelReadState)
def channel_read_state(channel_id: int, db: DBSession, current_user: CurrentUser):
    get_member_channel(db, current_user.id, channel_id)
    return ChannelReadState(latest_id=db.scalar(select(func.max(Notification.id)).where(
        Notification.id.in_(visible_ids(current_user.id)), Notification.channel_id == channel_id,
    )) or 0)


@router.post("/channels/{channel_id}/read", status_code=204)
def read_channel(channel_id: int, payload: ReadThroughRequest, db: DBSession, current_user: CurrentUser):
    get_member_channel(db, current_user.id, channel_id)
    db.execute(update(Notification).where(
        Notification.id.in_(visible_ids(current_user.id)), Notification.channel_id == channel_id,
        Notification.kind != "feedback_returned",
        Notification.user_id == current_user.id, Notification.id <= payload.through_id, Notification.read_at.is_(None),
    ).values(read_at=datetime.now(timezone.utc)).execution_options(synchronize_session=False))
    db.commit()

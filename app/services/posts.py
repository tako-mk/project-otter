from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import Channel, Group, Post, Subject, User
from app.services.membership import get_member_channel


POST_CHANNEL_TYPES = ("chat", "announcement", "group")


def require_post_channel(channel: Channel):
    if channel.channel_type not in POST_CHANNEL_TYPES:
        raise HTTPException(status_code=409, detail="チャット・連絡・グループチャネルの投稿で利用できます")


def require_post_permission(channel: Channel, user: User):
    require_post_channel(channel)
    if channel.channel_type == "announcement" and user.user_type != "teacher":
        raise HTTPException(status_code=403, detail="連絡チャネルへの投稿・編集・削除は教員のみ行えます")


def editable_post(db: Session, user: User, post_id: int) -> Post:
    post = db.get(Post, post_id)
    if post is None or post.deleted_at is not None or post.channel_id is None:
        raise HTTPException(status_code=404, detail="投稿が見つかりません")
    group_id = db.scalar(select(Subject.group_id).join(Channel, Channel.subject_id == Subject.id).where(
        Channel.id == post.channel_id,
    ))
    if group_id is None:
        raise HTTPException(status_code=404, detail="投稿のグループが見つかりません")
    # Match membership and subject management: lock group before locking the post.
    db.execute(select(Group.id).where(Group.id == group_id).with_for_update()).first()
    post = db.scalar(select(Post).where(Post.id == post_id).with_for_update().execution_options(populate_existing=True))
    if post is None or post.deleted_at is not None:
        raise HTTPException(status_code=404, detail="投稿が見つかりません")
    channel = get_member_channel(db, user.id, post.channel_id)
    if post.user_id != user.id:
        raise HTTPException(status_code=403, detail="自分の投稿だけを編集・削除できます")
    require_post_permission(channel, user)
    return post


def mark_post_change(db: Session, post: Post):
    post.change_version = db.scalar(update(Channel).where(Channel.id == post.channel_id)
        .values(posts_version=Channel.posts_version + 1).returning(Channel.posts_version).execution_options(synchronize_session=False))

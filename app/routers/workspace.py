from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Channel, ChannelMember, File, Group, Post, Subject, User
from app.schemas.file import FileResponse
from app.services.files import replace_post_files
from app.schemas.channel import ChannelCreateRequest, ChannelResponse
from app.schemas.group import GroupResponse
from app.schemas.post import PostCreateRequest, PostResponse, PostHistoryPage, PostSyncPage, PostUpdateRequest
from app.schemas.subject import SubjectResponse
from app.services.auth_services import get_current_user
from app.services.posts import editable_post, mark_post_change, require_post_channel, require_post_permission
from app.services.notifications import notify_channel
from app.services.subjects import managed_subject
from app.services.channels import validate_channel_members
from app.services.membership import (
    get_member_channel,
    lock_member_channel,
    get_member_group,
    get_member_subject,
    member_group_ids,
    member_subject_ids,
    visible_channel_ids,
)

router = APIRouter(tags=["workspace"])

DBSession = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]


@router.get("/groups", response_model=list[GroupResponse])
def list_groups(db: DBSession, current_user: CurrentUser):
    groups = select(Group).where(Group.id.in_(member_group_ids(current_user.id)))
    return db.scalars(groups.order_by(Group.sort_order, Group.id)).all()


@router.get("/groups/{group_id}/subjects", response_model=list[SubjectResponse])
def list_subjects(group_id: int, db: DBSession, current_user: CurrentUser):
    group = get_member_group(db, current_user.id, group_id)
    subjects = select(Subject).where(
        Subject.group_id == group.id,
        Subject.id.in_(member_subject_ids(current_user.id)),
    )
    return db.scalars(subjects.order_by(Subject.id)).all()


@router.get("/subjects/{subject_id}/channels", response_model=list[ChannelResponse])
def list_channels(subject_id: int, db: DBSession, current_user: CurrentUser):
    subject = get_member_subject(db, current_user.id, subject_id)
    channels = select(Channel).where(Channel.subject_id == subject.id, Channel.id.in_(visible_channel_ids(current_user.id)))
    return db.scalars(channels.order_by(Channel.id)).all()


@router.post(
    "/subjects/{subject_id}/channels",
    response_model=ChannelResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_channel(
    subject_id: int,
    payload: ChannelCreateRequest,
    db: DBSession,
    current_user: CurrentUser,
):
    if current_user.user_type != "teacher":
        raise HTTPException(status_code=403, detail="チャンネルの作成には教員権限が必要です")
    managed_subject(db, current_user, subject_id)
    subject = get_member_subject(db, current_user.id, subject_id)

    if payload.channel_type == "group":
        validate_channel_members(db, subject, payload.member_ids)

    channel = Channel(
        subject_id=subject.id,
        name=payload.name,
        channel_type=payload.channel_type,
    )
    db.add(channel)
    db.flush()
    if payload.channel_type == "group":
        db.add_all([ChannelMember(channel_id=channel.id, user_id=user_id) for user_id in payload.member_ids])
        db.flush()
    response = ChannelResponse.model_validate(channel)
    db.commit()
    return response


@router.get("/channels/{channel_id}/posts", response_model=list[PostResponse])
def list_posts(channel_id: int, db: DBSession, current_user: CurrentUser):
    channel = get_member_channel(db, current_user.id, channel_id)
    posts = (
        select(Post, User.username)
        .outerjoin(User, User.id == Post.user_id)
        .where(Post.channel_id == channel.id, Post.deleted_at.is_(None))
        .order_by(Post.id)
    )
    rows = db.execute(posts).all()
    attachments = {}
    if rows:
        for file in db.scalars(select(File).where(File.post_id.in_([post.id for post, _ in rows])).order_by(File.id)):
            attachments.setdefault(file.post_id, []).append(FileResponse.model_validate(file))
    return [PostResponse.model_validate(post).model_copy(update={"username": username, "files": attachments.get(post.id, [])}) for post, username in rows]


@router.post(
    "/channels/{channel_id}/posts",
    response_model=PostResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_post(
    channel_id: int,
    payload: PostCreateRequest,
    db: DBSession,
    current_user: CurrentUser,
):
    channel = lock_member_channel(db, current_user.id, channel_id)
    require_post_permission(channel, current_user)

    post = Post(
        channel_id=channel.id,
        user_id=current_user.id,
        content=payload.content,
        is_update=False,
    )
    db.add(post)
    db.flush()
    replace_post_files(db, current_user, post, payload.file_ids)
    mark_post_change(db, post)
    db.flush()
    response = post_response(db, post, current_user.username)
    notify_channel(db, channel, current_user.id, "post_created", post_id=post.id)
    db.commit()
    return response


@router.patch("/posts/{post_id}", response_model=PostResponse)
def update_post(post_id: int, payload: PostUpdateRequest, db: DBSession, current_user: CurrentUser):
    post = editable_post(db, current_user, post_id)
    if payload.expected_version is not None and payload.expected_version != post.change_version:
        raise HTTPException(409, detail="この投稿は別の画面で更新されています。入力内容を控えてから、キャンセルして最新の投稿を確認してください。")
    content = payload.content if "content" in payload.model_fields_set else post.content
    if payload.file_ids is not None:
        replace_post_files(db, current_user, post, payload.file_ids)
        has_files = bool(payload.file_ids)
    else:
        has_files = db.scalar(select(File.id).where(File.post_id == post.id).limit(1)) is not None
    if not content and not has_files:
        raise HTTPException(422, detail="本文または添付ファイルが必要です")
    post.content = content
    post.is_update = True
    mark_post_change(db, post)
    db.flush()
    response = post_response(db, post, current_user.username)
    db.commit()
    return response


@router.delete("/posts/{post_id}", status_code=204)
def delete_post(post_id: int, db: DBSession, current_user: CurrentUser):
    post = editable_post(db, current_user, post_id)
    post.deleted_at = datetime.now(timezone.utc)
    mark_post_change(db, post)
    db.commit()


def post_response(db: Session, post: Post, username: str):
    files = db.scalars(select(File).where(File.post_id == post.id).order_by(File.id)).all()
    return PostResponse.model_validate(post).model_copy(update={"username": username, "files": [FileResponse.model_validate(file) for file in files]})


@router.get("/channels/{channel_id}/posts/sync", response_model=PostSyncPage)
def sync_posts(channel_id: int, db: DBSession, current_user: CurrentUser,
    after: Annotated[int | None, Query(ge=0, le=9223372036854775807)] = None,
):
    channel = get_member_channel(db, current_user.id, channel_id)
    require_post_channel(channel)
    ceiling = db.scalar(select(Channel.posts_version).where(Channel.id == channel_id))
    if after is not None and after > ceiling:
        raise HTTPException(409, detail="更新位置が変わっています。入力内容を控えてから画面を更新してください。")
    query = select(Post, User.username).outerjoin(User, User.id == Post.user_id).where(Post.channel_id == channel_id)
    if after is None:
        initial = db.execute(query.where(Post.deleted_at.is_(None)).order_by(Post.id.desc()).limit(51)).all()
        has_older = len(initial) > 50
        rows = list(reversed(initial[:50]))
        has_more = False
    else:
        rows = db.execute(query.where(Post.change_version > after, Post.change_version <= ceiling).order_by(Post.change_version, Post.id).limit(201)).all()
        has_more = len(rows) > 200
        rows = rows[:200]
    cursor = rows[-1][0].change_version if has_more else ceiling
    attachments = {}
    ids = [post.id for post, _ in rows if post.deleted_at is None]
    if ids:
        for file in db.scalars(select(File).where(File.post_id.in_(ids)).order_by(File.id)):
            attachments.setdefault(file.post_id, []).append(FileResponse.model_validate(file))
    posts = [PostResponse.model_validate(post).model_copy(update={"username": username, "files": attachments.get(post.id, [])}) for post, username in rows if post.deleted_at is None]
    return PostSyncPage(cursor=cursor, posts=posts, deleted_ids=[post.id for post, _ in rows if post.deleted_at is not None], has_more=has_more,
        oldest_id=posts[0].id if after is None and posts else None,
        newest_id=posts[-1].id if after is None and posts else None,
        has_older=has_older if after is None else False)


@router.get("/channels/{channel_id}/posts/history", response_model=PostHistoryPage)
def post_history(channel_id: int, db: DBSession, current_user: CurrentUser,
    before_id: Annotated[int | None, Query(gt=0, le=9223372036854775807)] = None,
    after_id: Annotated[int | None, Query(gt=0, le=9223372036854775807)] = None,
    around_id: Annotated[int | None, Query(gt=0, le=9223372036854775807)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
):
    channel = get_member_channel(db, current_user.id, channel_id)
    require_post_channel(channel)
    if sum(value is not None for value in (before_id, after_id, around_id)) > 1:
        raise HTTPException(422, detail="before_id・after_id・around_idはいずれか1つだけ指定してください")
    cursor = db.scalar(select(Channel.posts_version).where(Channel.id == channel_id))
    query = select(Post, User.username).outerjoin(User, User.id == Post.user_id).where(Post.channel_id == channel_id, Post.deleted_at.is_(None))
    if around_id is not None:
        target = db.execute(query.where(Post.id == around_id)).first()
        if target is None:
            raise HTTPException(404, detail="この投稿は現在利用できません")
        before_count = (limit - 1) // 2
        before = db.execute(query.where(Post.id < around_id).order_by(Post.id.desc()).limit(before_count)).all() if before_count else []
        after = db.execute(query.where(Post.id > around_id).order_by(Post.id).limit(limit - 1 - len(before))).all() if limit > 1 else []
        rows = list(reversed(before)) + [target] + after
    elif after_id is not None:
        rows = db.execute(query.where(Post.id > after_id).order_by(Post.id).limit(limit)).all()
    else:
        previous = query.where(Post.id < before_id) if before_id is not None else query
        rows = list(reversed(db.execute(previous.order_by(Post.id.desc()).limit(limit)).all()))
    files = {}
    if rows:
        for file in db.scalars(select(File).where(File.post_id.in_([post.id for post, _ in rows])).order_by(File.id)):
            files.setdefault(file.post_id, []).append(FileResponse.model_validate(file))
    posts = [PostResponse.model_validate(post).model_copy(update={"username": username, "files": files.get(post.id, [])}) for post, username in rows]
    first = posts[0].id if posts else None
    last = posts[-1].id if posts else None
    active = select(Post.id).where(Post.channel_id == channel_id, Post.deleted_at.is_(None))
    older = bool(db.scalar(select(active.where(Post.id < first).exists()))) if first is not None else bool(after_id and db.scalar(select(active.where(Post.id <= after_id).exists())))
    newer = bool(db.scalar(select(active.where(Post.id > last).exists()))) if last is not None else bool(before_id and db.scalar(select(active.where(Post.id >= before_id).exists())))
    return PostHistoryPage(cursor=cursor, posts=posts, oldest_id=first, newest_id=last, has_older=older, has_newer=newer)

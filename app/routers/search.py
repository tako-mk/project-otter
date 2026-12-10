import json
import re
import shlex
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import Channel, File, Post, Subject, User
from app.schemas.search import PostSearchItem, PostSearchPage, SearchChannel, SearchFile
from app.services.auth_services import get_current_user
from app.services.membership import get_member_group, visible_channel_ids
from app.services.posts import POST_CHANNEL_TYPES

router = APIRouter(tags=["search"])
DBSession = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]


def visible_channels(db, user_id, group_id):
    return db.execute(select(Channel, Subject).join(Subject, Subject.id == Channel.subject_id).where(
        Subject.group_id == group_id, Channel.id.in_(visible_channel_ids(user_id)), Subject.deleted_at.is_(None),
        Channel.deleted_at.is_(None), Channel.channel_type.in_(POST_CHANNEL_TYPES),
    ).order_by(Subject.id, Channel.id)).all()


def channel_options(rows):
    result = []
    for channel, subject in rows:
        name = channel.name or ""
        qualified = (subject.name or "教科") + "/" + (channel.name or "名前未設定")
        names = [row[0].name.casefold() if row[0].name else "" for row in rows]
        value = name if name and names.count(name.casefold()) == 1 and not re.fullmatch(r"<#\d+>", name) else qualified
        # Use a stable Discord-style channel mention when the qualified name is still ambiguous.
        collisions = sum(((s.name or "教科") + "/" + (c.name or "名前未設定")).casefold() == value.casefold() or (c.name or "").casefold() == value.casefold() for c, s in rows)
        if value == qualified and (collisions != 1 or re.fullmatch(r"<#\d+>", value)):
            value = f"<#{channel.id}>"
        encoded = json.dumps(value, ensure_ascii=False) if re.search(r"[\s\"'\\]", value) else value
        if len(encoded) > 450:
            encoded = f"<#{channel.id}>"
        result.append(SearchChannel(id=channel.id, name=channel.name, subject_id=subject.id, subject_name=subject.name, query_token="channel:" + encoded))
    return result


def parse_query(query):
    try:
        lexer = shlex.shlex(query, posix=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        lexer.quotes = '"'
        tokens = list(lexer)
    except ValueError:
        raise HTTPException(422, '引用符を閉じてください。例: channel:"連絡 チャネル" 資料') from None
    filters, keywords = [], []
    for token in tokens:
        if token.lower().startswith("channel:"):
            value = token[len("channel:"):]
            if not value:
                raise HTTPException(422, "channel:の後にチャネル名を指定してください")
            filters.append(value)
        elif token:
            keywords.append(token)
    if len(filters) > 1:
        raise HTTPException(422, "channel:は1つだけ指定してください")
    return keywords, filters[0] if filters else None


def resolve_channel(value, options):
    if value is None:
        return None
    mention = re.fullmatch(r"<#(\d+)>", value)
    if mention:
        matches = [option for option in options if option.id == int(mention[1])]
    else:
        matches = [option for option in options if (option.name or "").casefold() == value.casefold()]
        if not matches:
            matches = [option for option in options if ((option.subject_name or "教科") + "/" + (option.name or "名前未設定")).casefold() == value.casefold()]
    if len(matches) != 1:
        if len(matches) > 1:
            raise HTTPException(422, "同名のチャネルがあります。候補から教科名付きのチャネルを選んでください。")
        raise HTTPException(422, "このクラスで利用できるチャネルを指定してください")
    return matches[0]


@router.get("/groups/{group_id}/search/channels", response_model=list[SearchChannel])
def search_channels(group_id: int, db: DBSession, current_user: CurrentUser):
    get_member_group(db, current_user.id, group_id)
    return channel_options(visible_channels(db, current_user.id, group_id))


@router.get("/groups/{group_id}/search", response_model=PostSearchPage)
def search_posts(group_id: int, db: DBSession, current_user: CurrentUser,
    q: Annotated[str, Query(max_length=500)] = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0, le=2147483647)] = 0,
):
    get_member_group(db, current_user.id, group_id)
    keywords, channel_filter = parse_query(q)
    rows = visible_channels(db, current_user.id, group_id)
    options = channel_options(rows)
    channel = resolve_channel(channel_filter, options)
    query = select(Post, User.username, Channel, Subject).join(Channel, Channel.id == Post.channel_id).join(Subject, Subject.id == Channel.subject_id).outerjoin(User, User.id == Post.user_id).where(
        Subject.group_id == group_id, Channel.id.in_(visible_channel_ids(current_user.id)), Subject.deleted_at.is_(None),
        Channel.channel_type.in_(POST_CHANNEL_TYPES), Channel.deleted_at.is_(None), Post.deleted_at.is_(None),
    )
    if channel:
        query = query.where(Channel.id == channel.id)
    for term in keywords:
        file_match = select(File.id).where(File.post_id == Post.id, func.lower(File.filename).contains(term.lower(), autoescape=True)).exists()
        query = query.where(or_(func.lower(Post.content).contains(term.lower(), autoescape=True), file_match))
    total = db.scalar(select(func.count()).select_from(query.with_only_columns(Post.id).subquery()))
    results = db.execute(query.order_by(Post.created_at.desc(), Post.id.desc()).limit(limit).offset(offset)).all()
    files = {}
    if results:
        for file in db.scalars(select(File).where(File.post_id.in_([post.id for post, *_ in results])).order_by(File.id)):
            files.setdefault(file.post_id, []).append(SearchFile(id=file.id, filename=file.filename))
    return PostSearchPage(items=[PostSearchItem(post_id=post.id, group_id=group_id, subject_id=subject.id, subject_name=subject.name,
        channel_id=channel.id, channel_name=channel.name, username=username, created_at=post.created_at,
        content_excerpt=(post.content or "")[:500], files=files.get(post.id, [])) for post, username, channel, subject in results],
        total=total, limit=limit, offset=offset, keywords=keywords, channel=channel)

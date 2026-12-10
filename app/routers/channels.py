from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import ChannelMember, Subject, User
from app.schemas.channel import ChannelDeleteRequest, ChannelRenameRequest, ChannelResponse, ChannelMembersResponse, ChannelMembersUpdateRequest
from app.services.auth_services import get_current_user
from app.services.channels import managed_channel, group_channel_members, validate_channel_members

router = APIRouter(tags=["channel settings"])
DBSession = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]


@router.get("/channels/{channel_id}/settings", response_model=ChannelResponse)
def get_channel_settings(channel_id: int, db: DBSession, current_user: CurrentUser):
    return managed_channel(db, current_user, channel_id)


@router.patch("/channels/{channel_id}", response_model=ChannelResponse)
def rename_channel(channel_id: int, payload: ChannelRenameRequest, db: DBSession, current_user: CurrentUser):
    channel = managed_channel(db, current_user, channel_id)
    channel.name = payload.name
    db.flush()
    response = ChannelResponse.model_validate(channel)
    db.commit()
    return response


@router.delete("/channels/{channel_id}", status_code=204)
def delete_channel(channel_id: int, payload: ChannelDeleteRequest, db: DBSession, current_user: CurrentUser):
    channel = managed_channel(db, current_user, channel_id)
    if payload.confirm_name != channel.name:
        raise HTTPException(status_code=422, detail="確認用のチャネル名が一致しません")
    channel.deleted_at = datetime.now(timezone.utc)
    db.commit()


@router.get("/channels/{channel_id}/members", response_model=ChannelMembersResponse)
def get_channel_members(channel_id: int, db: DBSession, current_user: CurrentUser):
    channel = managed_channel(db, current_user, channel_id)
    return group_channel_members(db, channel)


@router.put("/channels/{channel_id}/members", response_model=ChannelMembersResponse)
def update_channel_members(channel_id: int, payload: ChannelMembersUpdateRequest, db: DBSession, current_user: CurrentUser):
    # Group/subject/channel locks serialize membership changes with posting and management.
    channel = managed_channel(db, current_user, channel_id)
    if channel.channel_type != "group":
        raise HTTPException(409, "メンバー管理はグループチャネルで利用できます")
    current = set(db.scalars(select(ChannelMember.user_id).where(ChannelMember.channel_id == channel.id)))
    if current != set(payload.expected_member_ids):
        raise HTTPException(409, "参加メンバーは別の画面で変更されています。選択内容を控えてから最新のメンバーを読み込んでください。")
    selected = validate_channel_members(db, db.get(Subject, channel.subject_id), payload.member_ids)
    db.execute(delete(ChannelMember).where(ChannelMember.channel_id == channel.id,
        ChannelMember.user_id.not_in(selected)).execution_options(synchronize_session=False))
    db.add_all([ChannelMember(channel_id=channel.id, user_id=user_id) for user_id in selected - current])
    db.flush()
    response = group_channel_members(db, channel)
    db.commit()
    return response

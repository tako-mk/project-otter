from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Group, GroupMember, Subject, SubjectMember, User
from app.models.group_invitation import GroupInvitation
from app.schemas.group import GroupOrderRequest, GroupResponse
from app.schemas.group_settings import (
    GroupDeleteRequest, GroupMemberResponse, GroupMemberSubjectsRequest,
    GroupRenameRequest, GroupSettingsResponse,
)
from app.services.auth_services import get_current_user
from app.services.subjects import ensure_subject_teachers_remain
from app.services.groups import group_members, managed_group, require_teacher
from app.services.membership import get_member_group, member_group_ids

router = APIRouter(tags=["group settings"])
DBSession = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]


@router.get("/groups/{group_id}/settings", response_model=GroupSettingsResponse)
def get_group_settings(group_id: int, db: DBSession, current_user: CurrentUser):
    require_teacher(current_user)
    group = get_member_group(db, current_user.id, group_id)
    return GroupSettingsResponse(
        group=group,
        subjects=db.scalars(select(Subject).where(Subject.group_id == group.id, Subject.deleted_at.is_(None)).order_by(Subject.id)).all(),
        members=group_members(db, group.id),
        active_child_count=db.scalar(select(func.count()).select_from(Group).where(
            Group.parent_id == group.id, Group.deleted_at.is_(None),
        )),
    )


@router.patch("/groups/{group_id}", response_model=GroupResponse)
def rename_group(group_id: int, payload: GroupRenameRequest, db: DBSession, current_user: CurrentUser):
    group = managed_group(db, current_user, group_id)
    group.name = payload.name
    db.flush()
    response = GroupResponse.model_validate(group)
    db.commit()
    return response


@router.get("/groups/{group_id}/members", response_model=list[GroupMemberResponse])
def list_group_members(group_id: int, db: DBSession, current_user: CurrentUser):
    require_teacher(current_user)
    get_member_group(db, current_user.id, group_id)
    return group_members(db, group_id)


@router.put("/groups/{group_id}/members/{user_id}/subjects", response_model=GroupMemberResponse)
def set_member_subjects(
    group_id: int, user_id: int, payload: GroupMemberSubjectsRequest,
    db: DBSession, current_user: CurrentUser,
):
    managed_group(db, current_user, group_id)
    if db.scalar(select(GroupMember.id).where(GroupMember.group_id == group_id, GroupMember.user_id == user_id)) is None:
        raise HTTPException(status_code=404, detail="メンバーが見つかりません")
    allowed = set(db.scalars(select(Subject.id).where(Subject.group_id == group_id, Subject.deleted_at.is_(None))))
    requested = set(payload.subject_ids)
    if not requested.issubset(allowed):
        raise HTTPException(status_code=422, detail="このグループ内の教科を指定してください")
    ensure_subject_teachers_remain(db, group_id, db.get(User, user_id), requested)
    db.execute(delete(SubjectMember).where(SubjectMember.user_id == user_id, SubjectMember.subject_id.in_(allowed)))
    db.add_all([SubjectMember(user_id=user_id, subject_id=subject_id) for subject_id in requested])
    db.flush()
    response = next(member for member in group_members(db, group_id) if member.user_id == user_id)
    db.commit()
    return response


@router.delete("/groups/{group_id}/members/{user_id}", status_code=204)
def remove_group_member(group_id: int, user_id: int, db: DBSession, current_user: CurrentUser):
    managed_group(db, current_user, group_id)
    target = db.get(User, user_id)
    if target is None or db.scalar(select(GroupMember.id).where(
        GroupMember.group_id == group_id, GroupMember.user_id == user_id,
    )) is None:
        raise HTTPException(status_code=404, detail="メンバーが見つかりません")
    other_teacher = db.scalar(select(User.id).join(GroupMember, GroupMember.user_id == User.id).where(
        GroupMember.group_id == group_id, User.user_type == "teacher", User.id != user_id,
    ).limit(1))
    if target.user_type == "teacher" and other_teacher is None:
        raise HTTPException(status_code=409, detail="最後の教員は所属解除できません。先に別の教員を招待してください")
    ensure_subject_teachers_remain(db, group_id, target, set())
    subject_ids = select(Subject.id).where(Subject.group_id == group_id)
    db.execute(delete(SubjectMember).where(SubjectMember.user_id == user_id, SubjectMember.subject_id.in_(subject_ids)))
    db.execute(delete(GroupMember).where(GroupMember.group_id == group_id, GroupMember.user_id == user_id))
    # An invitation issued by a removed teacher must not continue granting access.
    db.execute(update(GroupInvitation).where(
        GroupInvitation.group_id == group_id, GroupInvitation.created_by == user_id,
        GroupInvitation.revoked_at.is_(None),
    ).values(revoked_at=datetime.now(timezone.utc)))
    db.commit()


@router.delete("/groups/{group_id}", status_code=204)
def delete_group(group_id: int, payload: GroupDeleteRequest, db: DBSession, current_user: CurrentUser):
    group = managed_group(db, current_user, group_id)
    if payload.confirm_name != group.name:
        raise HTTPException(status_code=422, detail="確認用のグループ名が一致しません")
    if db.scalar(select(Group.id).where(
        Group.parent_id == group_id, Group.deleted_at.is_(None),
    ).limit(1)) is not None:
        raise HTTPException(status_code=409, detail="子グループが残っています。先に子グループを削除してください")
    now = datetime.now(timezone.utc)
    group.deleted_at = now
    db.execute(update(GroupInvitation).where(
        GroupInvitation.group_id == group_id, GroupInvitation.revoked_at.is_(None),
    ).values(revoked_at=now))
    db.commit()


@router.put("/groups/order", response_model=list[GroupResponse])
def reorder_groups(payload: GroupOrderRequest, db: DBSession, current_user: CurrentUser):
    require_teacher(current_user)
    requested = payload.group_ids
    if len(requested) != len(set(requested)):
        raise HTTPException(status_code=422, detail="同じグループを重複して指定できません")
    # Lock in ID order so concurrent reorder requests cannot lock siblings in opposite orders.
    groups = db.scalars(select(Group).where(
        Group.parent_id == payload.parent_id,
        Group.deleted_at.is_(None),
        Group.id.in_(member_group_ids(current_user.id)),
    ).order_by(Group.id).with_for_update().execution_options(populate_existing=True)).all()
    # A membership can be removed while waiting for a group lock. Recheck with a fresh query.
    memberships = set(db.scalars(select(GroupMember.group_id).where(
        GroupMember.user_id == current_user.id, GroupMember.group_id.in_([group.id for group in groups]),
    )))
    by_id = {group.id: group for group in groups if group.id in memberships}
    if not set(requested).issubset(by_id):
        raise HTTPException(status_code=403, detail="同じ親を持つ、自分が所属するグループだけを指定してください")
    if set(requested) != set(by_id):
        raise HTTPException(status_code=409, detail="グループ一覧が変わりました。更新して並び替え直してください")
    for index, group_id in enumerate(requested):
        by_id[group_id].sort_order = index
    db.flush()
    response = [GroupResponse.model_validate(by_id[group_id]) for group_id in requested]
    db.commit()
    return response

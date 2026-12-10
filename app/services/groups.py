from datetime import timezone

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Group, GroupMember, Subject, SubjectMember, User
from app.schemas.group_settings import GroupMemberResponse
from app.services.membership import get_member_group


def require_teacher(user: User):
    if user.user_type != "teacher":
        raise HTTPException(status_code=403, detail="グループの作成・設定・招待の管理には教員権限が必要です")


def managed_group(db: Session, user: User, group_id: int) -> Group:
    require_teacher(user)
    group = db.scalar(
        select(Group).where(Group.id == group_id, Group.deleted_at.is_(None))
        .with_for_update().execution_options(populate_existing=True)
    )
    if group is None:
        raise HTTPException(status_code=404, detail="グループが見つかりません")
    # Check membership after obtaining the lock, including concurrent removals.
    return get_member_group(db, user.id, group.id)


def group_members(db: Session, group_id: int) -> list[GroupMemberResponse]:
    memberships = db.execute(
        select(User, func.min(GroupMember.created_at))
        .join(GroupMember, GroupMember.user_id == User.id)
        .where(GroupMember.group_id == group_id).group_by(User.id).order_by(User.id)
    ).all()
    subjects = {}
    for user_id, subject_id in db.execute(
        select(SubjectMember.user_id, SubjectMember.subject_id)
        .join(Subject, Subject.id == SubjectMember.subject_id).where(Subject.group_id == group_id, Subject.deleted_at.is_(None))
    ):
        subjects.setdefault(user_id, set()).add(subject_id)
    return [GroupMemberResponse(
        user_id=user.id, username=user.username, user_type=user.user_type,
        joined_at=joined.replace(tzinfo=timezone.utc) if joined.tzinfo is None else joined,
        subject_ids=sorted(subjects.get(user.id, set())),
    ) for user, joined in memberships]


def group_lineage(db: Session, group_id: int, *, lock: bool = False) -> list[Group]:
    chain = []
    seen = set()
    current_id = group_id
    while current_id is not None:
        if current_id in seen:
            raise HTTPException(status_code=409, detail="グループの親子関係が循環しています。管理者に確認してください")
        seen.add(current_id)
        group = db.get(Group, current_id)
        if group is None or group.deleted_at is not None:
            raise HTTPException(status_code=404 if not chain else 409, detail="参加先または親グループが利用できません")
        chain.append(group)
        current_id = group.parent_id
    chain.reverse()
    if lock:
        locked = []
        for index, group in enumerate(chain):
            expected_parent = chain[index - 1].id if index else None
            current = db.scalar(select(Group).where(
                Group.id == group.id, Group.deleted_at.is_(None),
            ).with_for_update().execution_options(populate_existing=True))
            if current is None or current.parent_id != expected_parent:
                raise HTTPException(status_code=409, detail="グループ階層が変更されました。招待内容を確認し直してください")
            locked.append(current)
        chain = locked
    return chain


def add_group_memberships(db: Session, user_id: int, groups: list[Group]) -> set[int]:
    existing = set(db.scalars(select(GroupMember.group_id).where(
        GroupMember.user_id == user_id, GroupMember.group_id.in_([group.id for group in groups]),
    )))
    db.add_all([GroupMember(group_id=group.id, user_id=user_id) for group in groups if group.id not in existing])
    return existing

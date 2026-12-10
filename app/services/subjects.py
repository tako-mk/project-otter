from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import GroupMember, Subject, SubjectMember, User
from app.services.groups import managed_group


def managed_subject(db: Session, user: User, subject_id: int) -> Subject:
    subject = db.get(Subject, subject_id)
    if subject is None or subject.deleted_at is not None or subject.group_id is None:
        raise HTTPException(status_code=404, detail="教科が見つかりません")
    managed_group(db, user, subject.group_id)
    subject = db.scalar(select(Subject).where(
        Subject.id == subject_id, Subject.deleted_at.is_(None),
    ).with_for_update().execution_options(populate_existing=True))
    if subject is None:
        raise HTTPException(status_code=404, detail="教科が見つかりません")
    return subject


def validate_subject_members(db: Session, group_id: int, user_ids: list[int]) -> set[int]:
    selected = set(user_ids)
    users = db.scalars(select(User).where(
        User.id.in_(selected),
        User.id.in_(select(GroupMember.user_id).where(GroupMember.group_id == group_id)),
    )).all()
    if selected != {user.id for user in users}:
        raise HTTPException(status_code=422, detail="参加者はこのグループのメンバーから選んでください")
    if not any(user.user_type == "teacher" for user in users):
        raise HTTPException(status_code=422, detail="担当教員を1人以上選んでください")
    return selected


def ensure_subject_teachers_remain(db: Session, group_id: int, user: User, retained: set[int]):
    if user.user_type != "teacher":
        return
    subjects = db.scalars(select(Subject).where(
        Subject.group_id == group_id, Subject.deleted_at.is_(None),
        Subject.id.in_(select(SubjectMember.subject_id).where(SubjectMember.user_id == user.id)),
        Subject.id.not_in(retained),
    )).all()
    for subject in subjects:
        other_teacher = db.scalar(select(User.id).join(SubjectMember, SubjectMember.user_id == User.id).where(
            SubjectMember.subject_id == subject.id, User.user_type == "teacher", User.id != user.id,
            User.id.in_(select(GroupMember.user_id).where(GroupMember.group_id == group_id)),
        ).limit(1))
        if other_teacher is None:
            raise HTTPException(status_code=409, detail=f"「{subject.name or '教科'}」の最後の担当教員は外せません。先に別の担当教員を設定してください")

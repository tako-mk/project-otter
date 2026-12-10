from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Channel, Group, Subject, SubjectMember, User
from app.schemas.subject import SubjectResponse
from app.schemas.subject_settings import (
    SubjectCreateRequest, SubjectDeleteRequest, SubjectMembersRequest,
    SubjectRenameRequest, SubjectSettingsResponse,
)
from app.services.auth_services import get_current_user
from app.services.groups import group_members, managed_group, require_teacher
from app.services.membership import get_member_group
from app.services.subjects import managed_subject, validate_subject_members

router = APIRouter(tags=["subjects"])
DBSession = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]


def settings_response(db: Session, subject: Subject) -> SubjectSettingsResponse:
    roster = group_members(db, subject.group_id)
    member_ids = set(db.scalars(select(SubjectMember.user_id).where(SubjectMember.subject_id == subject.id)))
    return SubjectSettingsResponse(
        subject=subject, group=db.get(Group, subject.group_id), group_members=roster,
        member_ids=[member.user_id for member in roster if member.user_id in member_ids],
    )


@router.get("/groups/{group_id}/subjects/manage", response_model=list[SubjectResponse])
def list_managed_subjects(group_id: int, db: DBSession, current_user: CurrentUser):
    require_teacher(current_user)
    get_member_group(db, current_user.id, group_id)
    return db.scalars(select(Subject).where(
        Subject.group_id == group_id, Subject.deleted_at.is_(None),
    ).order_by(Subject.id)).all()


@router.post("/groups/{group_id}/subjects", response_model=SubjectResponse, status_code=201)
def create_subject(group_id: int, payload: SubjectCreateRequest, db: DBSession, current_user: CurrentUser):
    managed_group(db, current_user, group_id)
    ids = validate_subject_members(db, group_id, payload.user_ids if payload.user_ids is not None else [current_user.id])
    subject = Subject(group_id=group_id, name=payload.name)
    db.add(subject)
    db.flush()
    db.add_all([SubjectMember(user_id=user_id, subject_id=subject.id) for user_id in ids])
    db.add(Channel(subject_id=subject.id, name="一般", channel_type="chat"))
    response = SubjectResponse.model_validate(subject)
    db.commit()
    return response


@router.get("/subjects/{subject_id}/settings", response_model=SubjectSettingsResponse)
def get_subject_settings(subject_id: int, db: DBSession, current_user: CurrentUser):
    subject = managed_subject(db, current_user, subject_id)
    return settings_response(db, subject)


@router.patch("/subjects/{subject_id}", response_model=SubjectResponse)
def rename_subject(subject_id: int, payload: SubjectRenameRequest, db: DBSession, current_user: CurrentUser):
    subject = managed_subject(db, current_user, subject_id)
    subject.name = payload.name
    db.flush()
    response = SubjectResponse.model_validate(subject)
    db.commit()
    return response


@router.put("/subjects/{subject_id}/members", response_model=SubjectSettingsResponse)
def set_subject_members(subject_id: int, payload: SubjectMembersRequest, db: DBSession, current_user: CurrentUser):
    subject = managed_subject(db, current_user, subject_id)
    ids = validate_subject_members(db, subject.group_id, payload.user_ids)
    db.execute(delete(SubjectMember).where(SubjectMember.subject_id == subject.id))
    db.add_all([SubjectMember(user_id=user_id, subject_id=subject.id) for user_id in ids])
    db.flush()
    response = settings_response(db, subject)
    db.commit()
    return response


@router.delete("/subjects/{subject_id}", status_code=204)
def delete_subject(subject_id: int, payload: SubjectDeleteRequest, db: DBSession, current_user: CurrentUser):
    subject = managed_subject(db, current_user, subject_id)
    if payload.confirm_name != subject.name:
        raise HTTPException(status_code=422, detail="確認用の教科名が一致しません")
    subject.deleted_at = datetime.now(timezone.utc)
    db.commit()

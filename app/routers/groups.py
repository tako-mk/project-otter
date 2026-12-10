from datetime import datetime, timedelta, timezone
import hashlib
import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Channel, Group, Subject, SubjectMember, User
from app.models.group_invitation import GroupInvitation, GroupInvitationSubject
from app.schemas.group import GroupCreateRequest, GroupResponse
from app.schemas.group_invitation import (
    GroupInvitationCreate, GroupInvitationCreated, GroupInvitationPreview,
    GroupInvitationResponse, GroupJoinResponse, InvitationCodeRequest,
)
from app.services.auth_services import get_current_user
from app.services.groups import add_group_memberships, group_lineage, managed_group, require_teacher
from app.services.membership import get_member_group, member_group_ids, member_subject_ids

router = APIRouter(tags=["groups"])
DBSession = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]


def utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def invitation_subjects(db: Session, invitation: GroupInvitation):
    return db.scalars(
        select(Subject).join(GroupInvitationSubject, GroupInvitationSubject.subject_id == Subject.id)
        .where(GroupInvitationSubject.invitation_id == invitation.id, Subject.group_id == invitation.group_id, Subject.deleted_at.is_(None))
        .order_by(Subject.id)
    ).all()


def invitation_response(db: Session, invitation: GroupInvitation):
    return GroupInvitationResponse(
        id=invitation.id, group_id=invitation.group_id, created_at=utc(invitation.created_at),
        expires_at=utc(invitation.expires_at),
        revoked_at=utc(invitation.revoked_at) if invitation.revoked_at else None,
        subject_ids=[subject.id for subject in invitation_subjects(db, invitation)],
    )


def find_invitation(db: Session, code: str):
    invitation = db.scalar(select(GroupInvitation).where(
        GroupInvitation.code_hash == hashlib.sha256(code.encode()).hexdigest(),
    ))
    if invitation is None:
        raise HTTPException(status_code=404, detail="招待が見つかりません。リンクを確認してください")
    return invitation


def validate_invitation(invitation: GroupInvitation):
    if invitation.revoked_at is not None or utc(invitation.expires_at) <= datetime.now(timezone.utc):
        raise HTTPException(status_code=410, detail="この招待は期限切れ、または無効化されています")


@router.post("/groups", response_model=GroupResponse, status_code=status.HTTP_201_CREATED)
def create_group(payload: GroupCreateRequest, db: DBSession, current_user: CurrentUser):
    require_teacher(current_user)
    ancestors = []
    if payload.parent_id is not None:
        get_member_group(db, current_user.id, payload.parent_id)
        ancestors = group_lineage(db, payload.parent_id, lock=True)
        get_member_group(db, current_user.id, payload.parent_id)
    last_order = db.scalar(select(func.max(Group.sort_order)).where(
        Group.parent_id == payload.parent_id, Group.deleted_at.is_(None),
    ))
    group = Group(name=payload.name, parent_id=payload.parent_id, sort_order=(last_order + 1) if last_order is not None else 0)
    db.add(group)
    db.flush()
    add_group_memberships(db, current_user.id, ancestors + [group])
    subject = Subject(group_id=group.id, name="全体")
    db.add(subject)
    db.flush()
    db.add_all([
        SubjectMember(subject_id=subject.id, user_id=current_user.id),
        Channel(subject_id=subject.id, name="一般", channel_type="chat"),
    ])
    response = GroupResponse.model_validate(group)
    db.commit()
    return response


@router.post("/groups/{group_id}/invitations", response_model=GroupInvitationCreated, status_code=201)
def create_invitation(group_id: int, payload: GroupInvitationCreate, db: DBSession, current_user: CurrentUser):
    group = managed_group(db, current_user, group_id)
    allowed = set(db.scalars(select(Subject.id).where(
        Subject.group_id == group.id, Subject.id.in_(member_subject_ids(current_user.id)),
    )))
    subject_ids = allowed if payload.subject_ids is None else set(payload.subject_ids)
    if not subject_ids.issubset(allowed):
        raise HTTPException(status_code=403, detail="招待対象にできるのは自分が所属するグループ内の教科だけです")
    code = secrets.token_urlsafe(24)
    invitation = GroupInvitation(
        group_id=group.id, created_by=current_user.id,
        code_hash=hashlib.sha256(code.encode()).hexdigest(),
        expires_at=datetime.now(timezone.utc) + timedelta(days=payload.expires_in_days),
    )
    db.add(invitation)
    db.flush()
    db.add_all([GroupInvitationSubject(invitation_id=invitation.id, subject_id=sid) for sid in subject_ids])
    db.flush()
    response = GroupInvitationCreated(**invitation_response(db, invitation).model_dump(), code=code)
    db.commit()
    return response


@router.get("/groups/{group_id}/invitations", response_model=list[GroupInvitationResponse])
def list_invitations(group_id: int, db: DBSession, current_user: CurrentUser):
    require_teacher(current_user)
    get_member_group(db, current_user.id, group_id)
    invitations = db.scalars(select(GroupInvitation).where(
        GroupInvitation.group_id == group_id,
        GroupInvitation.revoked_at.is_(None),
        GroupInvitation.expires_at > datetime.now(timezone.utc),
    ).order_by(GroupInvitation.id.desc())).all()
    return [invitation_response(db, invitation) for invitation in invitations]


@router.delete("/groups/{group_id}/invitations/{invitation_id}", status_code=204)
def revoke_invitation(group_id: int, invitation_id: int, db: DBSession, current_user: CurrentUser):
    managed_group(db, current_user, group_id)
    invitation = db.scalar(select(GroupInvitation).where(
        GroupInvitation.id == invitation_id, GroupInvitation.group_id == group_id,
    ).with_for_update())
    if invitation is None:
        raise HTTPException(status_code=404, detail="招待が見つかりません")
    if invitation.revoked_at is None:
        invitation.revoked_at = datetime.now(timezone.utc)
    db.commit()


@router.post("/group-invitations/preview", response_model=GroupInvitationPreview)
def preview_invitation(payload: InvitationCodeRequest, db: DBSession, current_user: CurrentUser):
    invitation = find_invitation(db, payload.code)
    validate_invitation(invitation)
    group = db.get(Group, invitation.group_id)
    if group is None or group.deleted_at is not None:
        raise HTTPException(status_code=404, detail="グループが見つかりません")
    lineage = group_lineage(db, group.id)
    already_member = db.scalar(select(Group.id).where(
        Group.id == group.id, Group.id.in_(member_group_ids(current_user.id)),
    )) is not None
    return GroupInvitationPreview(
        group=group, subjects=invitation_subjects(db, invitation), ancestor_groups=lineage[:-1],
        expires_at=utc(invitation.expires_at), already_member=already_member,
    )


@router.post("/group-invitations/join", response_model=GroupJoinResponse)
def join_group(payload: InvitationCodeRequest, db: DBSession, current_user: CurrentUser):
    invitation = find_invitation(db, payload.code)
    lineage = group_lineage(db, invitation.group_id, lock=True)
    group = lineage[-1]
    # Re-read after locking: revocation may have committed while this request waited.
    db.refresh(invitation)
    validate_invitation(invitation)
    existing_groups = add_group_memberships(db, current_user.id, lineage)
    existing = set(db.scalars(select(SubjectMember.subject_id).where(SubjectMember.user_id == current_user.id)))
    db.add_all([
        SubjectMember(user_id=current_user.id, subject_id=subject.id)
        for subject in invitation_subjects(db, invitation) if subject.id not in existing
    ])
    response = GroupJoinResponse(group=group, already_member=group.id in existing_groups)
    db.commit()
    return response

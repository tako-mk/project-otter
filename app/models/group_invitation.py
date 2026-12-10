from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class GroupInvitation(Base):
    __tablename__ = "group_invitations"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("public.groups.id", ondelete="CASCADE"), index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("public.users.id"))
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class GroupInvitationSubject(Base):
    __tablename__ = "group_invitation_subjects"

    invitation_id: Mapped[int] = mapped_column(
        ForeignKey("public.group_invitations.id", ondelete="CASCADE"), primary_key=True,
    )
    subject_id: Mapped[int] = mapped_column(
        ForeignKey("public.subjects.id", ondelete="CASCADE"), primary_key=True,
    )

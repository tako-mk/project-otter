from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class SubjectMember(Base):
    __tablename__ = "subject_members"

    # id 主キー
    id: Mapped[int] = mapped_column(
        BigInteger,
        Identity(always=True),
        primary_key=True
    )

    # ユーザー
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("public.users.id")
    )

    # 科目
    subject_id: Mapped[int | None] = mapped_column(
        ForeignKey("public.subjects.id")
    )

    # 作成日時
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )
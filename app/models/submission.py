from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Submission(Base):
    __tablename__ = "submissions"

    # id 主キー
    id: Mapped[int] = mapped_column(
        BigInteger,
        Identity(always=True),
        primary_key=True
    )

    # 提出する課題
    assignment_id: Mapped[int | None] = mapped_column(
        ForeignKey("public.assignments.id")
    )

    # 提出した生徒
    student_id: Mapped[int | None] = mapped_column(
        ForeignKey("public.users.id")
    )

    # 提出内容
    content: Mapped[str | None] = mapped_column(
        Text
    )

    # 作成日時
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )
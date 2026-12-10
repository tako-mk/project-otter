from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, Integer, CheckConstraint, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Assignment(Base):
    __tablename__ = "assignments"
    __table_args__ = (CheckConstraint("max_points BETWEEN 1 AND 100000", name="assignments_max_points_check"),)
    max_points: Mapped[int | None] = mapped_column(Integer)

    # id 主キー
    id: Mapped[int] = mapped_column(
        BigInteger,
        Identity(always=True),
        primary_key=True
    )

    # 所属チャンネル
    channel_id: Mapped[int | None] = mapped_column(
        ForeignKey("public.channels.id")
    )

    # 課題タイトル
    title: Mapped[str | None] = mapped_column(
        Text
    )

    # 課題説明
    description: Mapped[str | None] = mapped_column(
        Text
    )

    # 締切
    deadline: Mapped[datetime | None] = mapped_column(
        DateTime
    )

    # 作成日時
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

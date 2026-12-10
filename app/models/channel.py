from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, Text, func, text, CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Channel(Base):
    __tablename__ = "channels"
    __table_args__ = (CheckConstraint("posts_version >= 0", name="channels_posts_version_check"),)
    posts_version: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))

    # id 主キー
    id: Mapped[int] = mapped_column(
        BigInteger,
        Identity(always=True),
        primary_key=True
    )

    # 所属する科目
    subject_id: Mapped[int | None] = mapped_column(
        ForeignKey("public.subjects.id")
    )

    # チャンネル名
    name: Mapped[str | None] = mapped_column(
        Text
    )

    # チャンネルタイプ
    channel_type: Mapped[str | None] = mapped_column(
        Text
    )

    # 作成日時
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

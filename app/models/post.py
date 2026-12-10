from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Identity, Text, func, text, CheckConstraint, Index
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Post(Base):
    __tablename__ = "posts"
    __table_args__ = (
        CheckConstraint("change_version >= 0", name="posts_change_version_check"),
        Index("posts_channel_change_version_idx", "channel_id", "change_version"),
        Index("posts_channel_active_id_idx", "channel_id", "id", postgresql_where=text("deleted_at IS NULL")),
    )
    change_version: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))

    # id 主キー
    id: Mapped[int] = mapped_column(
        BigInteger,
        Identity(always=True),
        primary_key=True
    )

    # チャンネル
    channel_id: Mapped[int | None] = mapped_column(
        ForeignKey("public.channels.id")
    )

    # 投稿者
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("public.users.id")
    )

    # 投稿内容
    content: Mapped[str | None] = mapped_column(
        Text
    )

    # 作成日時
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )

    # 更新済みか
    is_update: Mapped[bool | None] = mapped_column(
        Boolean
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

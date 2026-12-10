from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, Integer, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Group(Base):
    __tablename__ = "groups"

    # id 主キー
    id: Mapped[int] = mapped_column(
        BigInteger,
        Identity(always=True),
        primary_key=True
    )

    # グループ名
    name: Mapped[str] = mapped_column(
        Text
    )

    # 親グループ
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("public.groups.id")
    )

    # 作成日時
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )
    # Deleted groups remain stored but cannot be accessed through the application.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    sort_order: Mapped[int] = mapped_column(Integer, server_default=text("0"))

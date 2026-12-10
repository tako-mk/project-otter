from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class GroupMember(Base):
    __tablename__ = "group_members"

    # id 主キー
    id: Mapped[int] = mapped_column(
        BigInteger,
        Identity(always=True),
        primary_key=True
    )

    # 所属するグループ
    group_id: Mapped[int | None] = mapped_column(
        ForeignKey("public.groups.id")
    )

    # 所属するユーザー
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("public.users.id")
    )

    # 作成日時
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )
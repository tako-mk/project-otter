from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, String, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        Index("users_email_change_token_hash_idx", "email_change_token_hash", unique=True),
    )

    # id 主キー
    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        server_default=text("nextval('public.users_id_seq'::regclass)")
    )

    # username ユーザーネーム
    username: Mapped[str] = mapped_column(
        String
    )

    # email メールアドレス
    email: Mapped[str] = mapped_column(
        String,
        unique=True
    )

    # password_hash パスワード（ハッシュ）
    password_hash: Mapped[str] = mapped_column(
        String
    )

    # user_type teacher / student
    user_type: Mapped[str] = mapped_column(
        String
    )

    auth_version: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    pending_email: Mapped[str | None] = mapped_column(String)
    email_change_token_hash: Mapped[str | None] = mapped_column(String(64))
    email_change_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # 作成日時
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )
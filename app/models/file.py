from datetime import datetime

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, DateTime, ForeignKey, Identity, Index, Text, func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class File(Base):
    __tablename__ = "files"
    __table_args__ = (
        CheckConstraint(
            "post_id IS NULL OR submission_id IS NULL",
            name="files_attachment_target_check",
        ),
        Index("files_submission_id_idx", "submission_id"),
    )

    # id 主キー
    id: Mapped[int] = mapped_column(
        BigInteger,
        Identity(always=True),
        primary_key=True
    )

    # ファイル名
    filename: Mapped[str | None] = mapped_column(
        Text
    )

    # オブジェクトストレージ上のパス
    path: Mapped[str | None] = mapped_column(
        Text
    )

    # アップロードしたユーザー
    uploaded_by: Mapped[int | None] = mapped_column(
        ForeignKey("public.users.id")
    )

    # 公開ファイルか
    is_public: Mapped[bool | None] = mapped_column(
        Boolean
    )

    # 添付された投稿
    post_id: Mapped[int | None] = mapped_column(
        ForeignKey("public.posts.id")
    )

    # 添付された課題提出
    submission_id: Mapped[int | None] = mapped_column(
        ForeignKey("public.submissions.id")
    )

    # 作成日時
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )
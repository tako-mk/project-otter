from datetime import date, datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, Text, func, String, Date, JSON, Index, text, CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class AIAnalysis(Base):
    __tablename__ = "ai_analysis"
    __table_args__ = (
        CheckConstraint("status IN ('legacy','queued','running','completed','failed')",name="ai_analysis_status_check"),
        Index("ai_analysis_user_history_idx", "user_id", "id"),
        Index("ai_analysis_active_user_idx", "user_id", unique=True, postgresql_where=text("status IN ('queued', 'running')"),sqlite_where=text("status IN ('queued', 'running')")),
        Index("ai_analysis_week_idx", "user_id", "week_start", unique=True, postgresql_where=text("week_start IS NOT NULL"),sqlite_where=text("week_start IS NOT NULL")),
    )
    status: Mapped[str] = mapped_column(String(20), server_default=text("'legacy'"))
    trigger: Mapped[str | None] = mapped_column(String(20))
    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    week_start: Mapped[date | None] = mapped_column(Date)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    run_token: Mapped[str | None] = mapped_column(String(36))
    model_name: Mapped[str | None] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(Text)
    source_scope: Mapped[dict | None] = mapped_column(JSON)


    # id 主キー
    id: Mapped[int] = mapped_column(
        BigInteger,
        Identity(always=True),
        primary_key=True
    )

    # 対象ユーザー
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("public.users.id")
    )

    # AIによる分析結果
    result: Mapped[str | None] = mapped_column(
        Text
    )

    # 作成日時
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )
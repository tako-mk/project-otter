from datetime import datetime
from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base


class SubmissionFeedback(Base):
    __tablename__ = "submission_feedback"
    __table_args__ = (
        CheckConstraint("version >= 0", name="submission_feedback_version_check"),
        CheckConstraint("(draft_score IS NULL AND draft_max_points IS NULL) OR (draft_score IS NOT NULL AND draft_max_points IS NOT NULL AND draft_max_points BETWEEN 1 AND 100000 AND draft_score BETWEEN 0 AND draft_max_points)", name="feedback_draft_score_check"),
        CheckConstraint("(published_score IS NULL AND published_max_points IS NULL) OR (published_score IS NOT NULL AND published_max_points IS NOT NULL AND published_max_points BETWEEN 1 AND 100000 AND published_score BETWEEN 0 AND published_max_points)", name="feedback_published_score_check"),
    )
    submission_id: Mapped[int] = mapped_column(ForeignKey("public.submissions.id", ondelete="CASCADE"), primary_key=True)
    draft_score: Mapped[int | None] = mapped_column(Integer)
    draft_max_points: Mapped[int | None] = mapped_column(Integer)
    published_score: Mapped[int | None] = mapped_column(Integer)
    published_max_points: Mapped[int | None] = mapped_column(Integer)
    draft_comment: Mapped[str | None] = mapped_column(Text)
    published_comment: Mapped[str | None] = mapped_column(Text)
    returned_by: Mapped[int | None] = mapped_column(ForeignKey("public.users.id", ondelete="SET NULL"))
    returned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("public.users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default=text("0"))

from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Identity, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        CheckConstraint("(kind = 'post_created' AND post_id IS NOT NULL AND assignment_id IS NULL AND submission_id IS NULL) OR (kind IN ('assignment_created', 'deadline_changed') AND assignment_id IS NOT NULL AND post_id IS NULL AND submission_id IS NULL) OR (kind = 'feedback_returned' AND assignment_id IS NOT NULL AND submission_id IS NOT NULL AND post_id IS NULL)", name="notifications_target_check"),
        Index("notifications_user_read_idx", "user_id", "read_at", "id"),
        Index("notifications_user_channel_idx", "user_id", "channel_id", "id"),
    )
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("public.users.id", ondelete="CASCADE"))
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("public.users.id", ondelete="SET NULL"))
    channel_id: Mapped[int] = mapped_column(ForeignKey("public.channels.id", ondelete="CASCADE"))
    post_id: Mapped[int | None] = mapped_column(ForeignKey("public.posts.id", ondelete="CASCADE"))
    assignment_id: Mapped[int | None] = mapped_column(ForeignKey("public.assignments.id", ondelete="CASCADE"))
    submission_id: Mapped[int | None] = mapped_column(ForeignKey("public.submissions.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

from datetime import datetime
from sqlalchemy import DateTime, ForeignKey, Index, func
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base


class ChannelMember(Base):
    __tablename__ = "channel_members"
    __table_args__ = (Index("channel_members_user_channel_idx", "user_id", "channel_id"),)
    channel_id: Mapped[int] = mapped_column(ForeignKey("public.channels.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("public.users.id", ondelete="CASCADE"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

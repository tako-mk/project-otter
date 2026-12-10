from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class NotificationResponse(BaseModel):
    id: int
    kind: Literal["post_created", "assignment_created", "deadline_changed", "feedback_returned"]
    created_at: datetime
    read_at: datetime | None
    actor_username: str | None
    group_id: int
    group_name: str
    subject_id: int
    subject_name: str | None
    channel_id: int
    channel_name: str | None
    channel_type: str | None
    post_id: int | None
    assignment_id: int | None
    submission_id: int | None = None
    title: str


class NotificationPage(BaseModel):
    items: list[NotificationResponse]
    next_before_id: int | None = None


class ChannelUnreadResponse(BaseModel):
    channel_id: int
    unread_count: int
    latest_id: int


class NotificationSummary(BaseModel):
    unread_count: int
    latest_id: int
    channels: list[ChannelUnreadResponse]


class ReadThroughRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    through_id: int = Field(ge=0, le=9223372036854775807)


class ChannelReadState(BaseModel):
    latest_id: int

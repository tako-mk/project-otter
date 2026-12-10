from datetime import datetime
from pydantic import BaseModel


class SearchChannel(BaseModel):
    id: int
    name: str | None
    subject_id: int
    subject_name: str | None
    query_token: str


class SearchFile(BaseModel):
    id: int
    filename: str | None


class PostSearchItem(BaseModel):
    post_id: int
    group_id: int
    subject_id: int
    subject_name: str | None
    channel_id: int
    channel_name: str | None
    username: str | None
    created_at: datetime
    content_excerpt: str
    files: list[SearchFile]


class PostSearchPage(BaseModel):
    items: list[PostSearchItem]
    total: int
    limit: int
    offset: int
    keywords: list[str]
    channel: SearchChannel | None = None

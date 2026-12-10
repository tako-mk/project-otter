from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.schemas.file import FileResponse

from app.schemas.base import RecordResponse


class PostCreate(BaseModel):
    channel_id: int | None = None
    user_id: int | None = None
    content: str | None = None
    is_update: bool | None = None


class PostResponse(PostCreate, RecordResponse):
    change_version: int = 0
    username: str | None = None
    files: list[FileResponse] = Field(default_factory=list)


FileID = Annotated[int, Field(gt=0)]


class PostCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    content: str | None = Field(default=None, min_length=1)
    file_ids: list[FileID] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def validate_post(self):
        if not self.content and not self.file_ids:
            raise ValueError("本文または添付ファイルが必要です")
        if len(self.file_ids) != len(set(self.file_ids)):
            raise ValueError("同じファイルを重複して添付できません")
        return self


class PostUpdateRequest(BaseModel):
    expected_version: int | None = Field(default=None, ge=0, le=9223372036854775807)
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    content: str | None = Field(default=None, min_length=1)
    file_ids: list[FileID] | None = Field(default=None, max_length=10)

    @model_validator(mode="after")
    def validate_changes(self):
        if not ({"content", "file_ids"} & self.model_fields_set):
            raise ValueError("変更する項目を指定してください")
        if "file_ids" in self.model_fields_set and self.file_ids is None:
            raise ValueError("file_idsには配列を指定してください")
        if self.file_ids is not None and len(self.file_ids) != len(set(self.file_ids)):
            raise ValueError("同じファイルを重複して添付できません")
        return self


class PostHistoryPage(BaseModel):
    cursor: int
    posts: list[PostResponse]
    oldest_id: int | None = None
    newest_id: int | None = None
    has_older: bool = False
    has_newer: bool = False


class PostSyncPage(PostHistoryPage):
    deleted_ids: list[int]
    has_more: bool = False

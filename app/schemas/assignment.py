from pydantic import BaseModel, ConfigDict, Field, NaiveDatetime, model_validator

from app.schemas.base import RecordResponse


class AssignmentCreate(BaseModel):
    channel_id: int | None = None
    title: str | None = None
    description: str | None = None
    max_points: int | None = Field(default=None, ge=1, le=100000, strict=True)
    deadline: NaiveDatetime | None = None


class AssignmentResponse(AssignmentCreate, RecordResponse):
    pass

class AssignmentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1)
    description: str | None = None
    max_points: int | None = Field(default=None, ge=1, le=100000, strict=True)
    deadline: NaiveDatetime | None = Field(
        default=None, description="締切日時。タイムゾーンなしの日本時間（JST）で指定します。",
    )


class AssignmentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    max_points: int | None = Field(default=None, ge=1, le=100000, strict=True)
    deadline: NaiveDatetime | None = None

    @model_validator(mode="after")
    def validate_changes(self):
        if not self.model_fields_set:
            raise ValueError("変更する項目を指定してください")
        if "title" in self.model_fields_set and self.title is None:
            raise ValueError("タイトルを入力してください")
        return self


class AssignmentDeleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm_title: str = Field(min_length=1, max_length=2000)

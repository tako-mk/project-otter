from pydantic import BaseModel, ConfigDict, Field

from app.schemas.base import RecordResponse


class GroupCreate(BaseModel):
    name: str
    parent_id: int | None = None


class GroupResponse(GroupCreate, RecordResponse):
    sort_order: int = 0


class GroupCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=100)
    parent_id: int | None = Field(default=None, gt=0)


class GroupOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    parent_id: int | None = Field(default=None, gt=0)
    group_ids: list[int] = Field(min_length=1, max_length=500)

from pydantic import AwareDatetime, BaseModel, ConfigDict


class RecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: AwareDatetime

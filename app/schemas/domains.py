from pydantic import BaseModel, ConfigDict


class DomainOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name_sk: str
    name_en: str
    description: str | None = None

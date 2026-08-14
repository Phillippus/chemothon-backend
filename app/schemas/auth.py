from pydantic import BaseModel, ConfigDict

from app.domain.models import UserRole


class TokenIssueRequest(BaseModel):
    name: str
    email: str
    role: UserRole


class TokenIssueResponse(BaseModel):
    user_id: int
    token: str  # plaintext token, shown exactly once at issuance


class CurrentUserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str
    role: UserRole

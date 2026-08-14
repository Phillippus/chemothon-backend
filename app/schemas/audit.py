from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.domain.models import AuditAction


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    table_name: str
    record_id: int
    action: AuditAction
    actor_user_id: int | None
    changed_at: datetime
    old_value: dict | None
    new_value: dict | None

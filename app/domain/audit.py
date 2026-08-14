from sqlalchemy.orm import Session

from app.domain.models import AuditAction, AuditLog


def record_audit(
    db: Session,
    *,
    table_name: str,
    record_id: int,
    action: AuditAction,
    actor_user_id: int | None,
    old_value: dict | None = None,
    new_value: dict | None = None,
) -> None:
    """Appends an audit_log row. Caller is responsible for committing the
    surrounding transaction so the audit entry lands atomically with the
    write it describes."""
    db.add(
        AuditLog(
            table_name=table_name,
            record_id=record_id,
            action=action,
            actor_user_id=actor_user_id,
            old_value=old_value,
            new_value=new_value,
        )
    )

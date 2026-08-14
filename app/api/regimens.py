from dataclasses import asdict
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db import get_db
from app.domain.audit import record_audit
from app.domain.models import AuditAction, AuditLog, Regimen, RegimenStatus, User
from app.engine.dosing import PatientInputs, compute_regimen
from app.engine.exceptions import MissingPatientInputError
from app.schemas.audit import AuditLogOut
from app.schemas.calculate import CalculateRequest, CalculateResponseOut
from app.schemas.regimens import RegimenDetailOut, RegimenReviewRequest, RegimenUpdateRequest

router = APIRouter(prefix="/regimens", tags=["regimens"])


def _get_or_404(db: Session, regimen_id: int) -> Regimen:
    regimen = db.get(Regimen, regimen_id)
    if regimen is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No regimen with id {regimen_id}")
    return regimen


@router.get("/{regimen_id}", response_model=RegimenDetailOut)
def get_regimen(regimen_id: int, db: Session = Depends(get_db)):
    return _get_or_404(db, regimen_id)


@router.post("/{regimen_id}/calculate", response_model=CalculateResponseOut)
def calculate_regimen(regimen_id: int, body: CalculateRequest, db: Session = Depends(get_db)):
    """The one deterministic dosing implementation both mobile apps call —
    dosing logic is never duplicated natively in the iOS/Android clients."""
    regimen = _get_or_404(db, regimen_id)
    patient = PatientInputs(**body.model_dump())
    try:
        result = compute_regimen(regimen, patient)
    except MissingPatientInputError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return CalculateResponseOut(**asdict(result))


@router.get("/{regimen_id}/versions", response_model=list[AuditLogOut])
def get_regimen_versions(regimen_id: int, db: Session = Depends(get_db)):
    _get_or_404(db, regimen_id)
    return (
        db.query(AuditLog)
        .filter(AuditLog.table_name == "regimen", AuditLog.record_id == regimen_id)
        .order_by(AuditLog.changed_at.desc())
        .all()
    )


@router.put("/{regimen_id}", response_model=RegimenDetailOut)
def update_regimen(
    regimen_id: int,
    body: RegimenUpdateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    regimen = _get_or_404(db, regimen_id)
    old_value = {
        "name_sk": regimen.name_sk,
        "name_en": regimen.name_en,
        "cycle_length_days": regimen.cycle_length_days,
    }

    update_data = body.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(regimen, field, value)
    db.flush()

    new_value = {
        "name_sk": regimen.name_sk,
        "name_en": regimen.name_en,
        "cycle_length_days": regimen.cycle_length_days,
    }
    record_audit(
        db,
        table_name="regimen",
        record_id=regimen.id,
        action=AuditAction.UPDATE,
        actor_user_id=user.id,
        old_value=old_value,
        new_value=new_value,
    )
    db.commit()
    db.refresh(regimen)
    return regimen


@router.post("/{regimen_id}/review", response_model=RegimenDetailOut)
def review_regimen(
    regimen_id: int,
    body: RegimenReviewRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    regimen = _get_or_404(db, regimen_id)
    old_value = {
        "status": regimen.status.value,
        "reviewed_by": regimen.reviewed_by,
        "reviewed_date": regimen.reviewed_date.isoformat() if regimen.reviewed_date else None,
    }

    regimen.status = RegimenStatus.REVIEWED
    regimen.reviewed_by = body.reviewed_by
    regimen.reviewed_date = date.today()
    db.flush()

    new_value = {
        "status": regimen.status.value,
        "reviewed_by": regimen.reviewed_by,
        "reviewed_date": regimen.reviewed_date.isoformat(),
    }
    record_audit(
        db,
        table_name="regimen",
        record_id=regimen.id,
        action=AuditAction.UPDATE,
        actor_user_id=user.id,
        old_value=old_value,
        new_value=new_value,
    )
    db.commit()
    db.refresh(regimen)
    return regimen

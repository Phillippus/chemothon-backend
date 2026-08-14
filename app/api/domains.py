from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.domain.models import Domain, Drug, DrugClass, Regimen, RegimenDrug
from app.schemas.domains import DomainOut
from app.schemas.regimens import RegimenSummaryOut

router = APIRouter(prefix="/domains", tags=["domains"])


@router.get("", response_model=list[DomainOut])
def list_domains(db: Session = Depends(get_db)):
    return db.query(Domain).order_by(Domain.code).all()


@router.get("/{code}/regimens", response_model=list[RegimenSummaryOut])
def list_domain_regimens(
    code: str,
    drug_class: DrugClass | None = Query(
        None, description="Cross-cutting filter, e.g. drug_class=adc to view ADC regimens across all domains."
    ),
    db: Session = Depends(get_db),
):
    domain = db.query(Domain).filter(Domain.code == code.upper()).first()
    if domain is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown domain code: {code}")

    query = db.query(Regimen).filter(Regimen.primary_domain_id == domain.id)
    if drug_class is not None:
        query = (
            query.join(RegimenDrug, RegimenDrug.regimen_id == Regimen.id)
            .join(Drug, Drug.id == RegimenDrug.drug_id)
            .filter(Drug.drug_class == drug_class)
            .distinct()
        )
    return query.order_by(Regimen.code).all()

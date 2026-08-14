from pydantic import BaseModel, model_validator

from app.domain.models import DoseUnitType


class CalculateRequest(BaseModel):
    weight_kg: float | None = None
    height_cm: float | None = None
    bsa_m2: float | None = None
    crcl_ml_min: float | None = None
    target_auc: float | None = None
    dose_level: int = 1

    @model_validator(mode="after")
    def _check_dose_level_range(self):
        if not 1 <= self.dose_level <= 10:
            raise ValueError("dose_level must be between 1 and 10")
        return self


class ComputedDrugDoseOut(BaseModel):
    drug_name: str
    dose_value: float | None
    dose_unit_type: DoseUnitType
    computed_dose_mg: float
    day_pattern: str
    instruction_lines: list[str]


class CalculateResponseOut(BaseModel):
    regimen_code: str
    bsa_m2: float | None
    cycle_length_days: int | None
    premedication_lines: list[str]
    drug_doses: list[ComputedDrugDoseOut]
    warnings: list[str]

"""The deterministic dosing engine.

This is the single implementation both mobile apps call (via the API's
POST /regimens/{id}/calculate) — no dosing logic is duplicated natively in
Swift or Kotlin. Ported from chemo_utils.py's Chemo/ChemoCBDCA/ChemoDDP/
ChemoMass/Flatdoser and ChemoThonHem.py's DA_EPOCH, generalized so that
per-regimen behaviour (BSA vs flat vs weight-based vs Calvert dosing, vial
splitting, dose-level scaling, dose capping) is data on RegimenDrug rather
than bespoke per-module Python.
"""
from dataclasses import dataclass, field

from app.domain.models import DoseUnitType, Regimen, RegimenDrug
from app.engine.bsa import bsa, calvert_carboplatin_dose_mg
from app.engine.cisplatin import split_cisplatin_instructions
from app.engine.exceptions import MissingPatientInputError


@dataclass
class PatientInputs:
    weight_kg: float | None = None
    height_cm: float | None = None
    bsa_m2: float | None = None  # if given, overrides weight/height BSA calculation
    crcl_ml_min: float | None = None
    target_auc: float | None = None
    dose_level: int = 1


@dataclass
class ComputedDrugDose:
    drug_name: str
    dose_value: float | None
    dose_unit_type: DoseUnitType
    computed_dose_mg: float
    day_pattern: str
    instruction_lines: list[str]


@dataclass
class RegimenCalculationResult:
    regimen_code: str
    bsa_m2: float | None
    cycle_length_days: int | None
    premedication_lines: list[str]
    drug_doses: list[ComputedDrugDose]
    warnings: list[str] = field(default_factory=list)


def resolve_bsa(patient: PatientInputs) -> float:
    if patient.bsa_m2 is not None:
        return patient.bsa_m2
    if patient.weight_kg is not None and patient.height_cm is not None:
        return bsa(patient.weight_kg, patient.height_cm)
    raise MissingPatientInputError("weight_kg and height_cm (or bsa_m2)")


def compute_dose_level_factor(dose_level: int) -> float:
    """Wilson-protocol style scaling used by DA-EPOCH: 1.2**(level-1)."""
    return round(1.2 ** (dose_level - 1), 4)


def _requires_bsa(regimen: Regimen) -> bool:
    return any(rd.dose_unit_type == DoseUnitType.BSA_MG_M2 for rd in regimen.drugs)


def compute_single_dose(regimen_drug: RegimenDrug, patient: PatientInputs, computed_bsa: float | None) -> float:
    unit = regimen_drug.dose_unit_type
    dose_value = float(regimen_drug.dose_value) if regimen_drug.dose_value is not None else None

    if unit == DoseUnitType.FLAT_MG:
        if dose_value is None:
            raise MissingPatientInputError(f"dose_value for flat-dose drug {regimen_drug.drug.inn_name}")
        dose = dose_value
    elif unit == DoseUnitType.WEIGHT_MG_KG:
        if patient.weight_kg is None:
            raise MissingPatientInputError("weight_kg")
        dose = round(dose_value * patient.weight_kg, 2)
    elif unit == DoseUnitType.AUC_CALVERT:
        if patient.crcl_ml_min is None:
            raise MissingPatientInputError("crcl_ml_min")
        target_auc = patient.target_auc if patient.target_auc is not None else dose_value
        if target_auc is None:
            raise MissingPatientInputError("target_auc")
        dose = calvert_carboplatin_dose_mg(patient.crcl_ml_min, target_auc)
    else:  # BSA_MG_M2
        if computed_bsa is None:
            raise MissingPatientInputError("weight_kg and height_cm (or bsa_m2)")
        dose = round(dose_value * computed_bsa, 2)

    if regimen_drug.scales_with_dose_level:
        dose = round(dose * compute_dose_level_factor(patient.dose_level), 2)

    if regimen_drug.max_dose_cap_mg is not None:
        dose = min(dose, float(regimen_drug.max_dose_cap_mg))

    return round(dose, 2)


def compute_regimen(regimen: Regimen, patient: PatientInputs) -> RegimenCalculationResult:
    warnings: list[str] = []

    computed_bsa = None
    if _requires_bsa(regimen):
        computed_bsa = resolve_bsa(patient)

    if regimen.supports_dose_level_adjustment and patient.dose_level != 1:
        factor = compute_dose_level_factor(patient.dose_level)
        warnings.append(
            f"Dose level {patient.dose_level} applied ({int(round(factor * 100))}% of baseline) "
            "to dose-level-adjusted drugs."
        )

    ordinal = 1
    premedication_lines = []
    for premed in regimen.premedications:
        premedication_lines.append(f"{ordinal}. {premed.note_sk}")
        ordinal += 1

    drug_doses: list[ComputedDrugDose] = []
    for rd in sorted(regimen.drugs, key=lambda x: x.sequence_order):
        computed_dose = compute_single_dose(rd, patient, computed_bsa)

        if rd.uses_vial_splitting:
            lines, ordinal = split_cisplatin_instructions(computed_dose, start_ordinal=ordinal)
        else:
            lines = [f"{ordinal}. {rd.drug.name_sk} {computed_dose} mg {rd.instruction_sk}".strip()]
            ordinal += 1

        drug_doses.append(
            ComputedDrugDose(
                drug_name=rd.drug.name_sk,
                dose_value=float(rd.dose_value) if rd.dose_value is not None else None,
                dose_unit_type=rd.dose_unit_type,
                computed_dose_mg=computed_dose,
                day_pattern=rd.day_pattern,
                instruction_lines=lines,
            )
        )

    if regimen.status.value != "reviewed":
        warnings.append(
            f"This regimen's clinical content has status '{regimen.status.value}' — "
            "not yet re-confirmed in the new system, verify before clinical use."
        )

    return RegimenCalculationResult(
        regimen_code=regimen.code,
        bsa_m2=computed_bsa,
        cycle_length_days=regimen.cycle_length_days,
        premedication_lines=premedication_lines,
        drug_doses=drug_doses,
        warnings=warnings,
    )

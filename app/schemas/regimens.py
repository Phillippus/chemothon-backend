from datetime import date

from pydantic import BaseModel, ConfigDict

from app.domain.models import (
    ContraindicationSeverity,
    DoseModificationAction,
    DoseUnitType,
    DrugClass,
    RegimenAdministrationSequence,
    RegimenStatus,
    SourceType,
)


class DrugOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    inn_name: str
    name_sk: str
    name_en: str | None = None
    drug_class: DrugClass | None = None


class RegimenDrugOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    drug: DrugOut
    sequence_order: int
    dose_value: float | None = None
    dose_unit_type: DoseUnitType
    max_dose_cap_mg: float | None = None
    uses_vial_splitting: bool
    scales_with_dose_level: bool
    day_pattern: str
    instruction_sk: str
    instruction_en: str | None = None


class RegimenPremedicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    note_sk: str
    note_en: str | None = None


class RegimenCitationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    citation_text: str
    doi_pmid: str | None = None
    source_type: SourceType | None = None


class RegimenEvidenceNoteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    note_sk: str
    note_en: str | None = None


class RegimenDoseModificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    trigger_condition: str
    modified_dose_value: float | None = None
    modified_dose_unit_type: DoseUnitType | None = None
    action: DoseModificationAction
    note: str | None = None


class RegimenContraindicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    condition_text: str
    severity: ContraindicationSeverity


class RegimenSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name_sk: str
    name_en: str | None = None
    primary_domain_id: int
    status: RegimenStatus
    administration_sequence: RegimenAdministrationSequence
    supports_dose_level_adjustment: bool


class RegimenDetailOut(RegimenSummaryOut):
    cycle_length_days: int | None = None
    paired_regimen_id: int | None = None
    dose_reduction_of_id: int | None = None
    dose_level_label: str | None = None
    reviewed_by: str | None = None
    reviewed_date: date | None = None
    source_file: str | None = None
    drugs: list[RegimenDrugOut] = []
    premedications: list[RegimenPremedicationOut] = []
    citations: list[RegimenCitationOut] = []
    evidence_notes: list[RegimenEvidenceNoteOut] = []
    dose_modifications: list[RegimenDoseModificationOut] = []
    contraindications: list[RegimenContraindicationOut] = []


class RegimenUpdateRequest(BaseModel):
    name_sk: str | None = None
    name_en: str | None = None
    cycle_length_days: int | None = None


class RegimenReviewRequest(BaseModel):
    reviewed_by: str

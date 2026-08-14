import pytest

from app.domain.models import (
    Domain,
    Drug,
    DoseUnitType,
    Regimen,
    RegimenDrug,
    RegimenPremedication,
    RegimenStatus,
)
from app.engine.dosing import PatientInputs, compute_regimen, compute_single_dose
from app.engine.exceptions import MissingPatientInputError


def make_regimen_drug(drug_name, dose_value, unit, **kwargs):
    drug = Drug(inn_name=drug_name, name_sk=drug_name, drug_class=None)
    rd = RegimenDrug(
        drug=drug,
        dose_value=dose_value,
        dose_unit_type=unit,
        day_pattern=kwargs.pop("day_pattern", "D1"),
        instruction_sk=kwargs.pop("instruction_sk", "iv"),
        sequence_order=kwargs.pop("sequence_order", 1),
        **kwargs,
    )
    return rd


def test_bsa_mg_m2_dose():
    rd = make_regimen_drug("oxaliplatin", 100, DoseUnitType.BSA_MG_M2)
    dose = compute_single_dose(rd, PatientInputs(bsa_m2=1.81), computed_bsa=1.81)
    assert dose == 181.0


def test_flat_mg_dose_ignores_bsa():
    rd = make_regimen_drug("dexamethasone", 8, DoseUnitType.FLAT_MG)
    dose = compute_single_dose(rd, PatientInputs(bsa_m2=1.81), computed_bsa=1.81)
    assert dose == 8.0


def test_weight_mg_kg_dose_requires_weight():
    rd = make_regimen_drug("bevacizumab", 7.5, DoseUnitType.WEIGHT_MG_KG)
    with pytest.raises(MissingPatientInputError):
        compute_single_dose(rd, PatientInputs(), computed_bsa=None)
    dose = compute_single_dose(rd, PatientInputs(weight_kg=80), computed_bsa=None)
    assert dose == 600.0


def test_auc_calvert_dose_requires_crcl():
    rd = make_regimen_drug("carboplatin", 5, DoseUnitType.AUC_CALVERT)
    with pytest.raises(MissingPatientInputError):
        compute_single_dose(rd, PatientInputs(), computed_bsa=None)
    dose = compute_single_dose(rd, PatientInputs(crcl_ml_min=60), computed_bsa=None)
    assert dose == 425.0


def test_auc_calvert_target_auc_override():
    rd = make_regimen_drug("carboplatin", 5, DoseUnitType.AUC_CALVERT)
    dose = compute_single_dose(rd, PatientInputs(crcl_ml_min=60, target_auc=6), computed_bsa=None)
    assert dose == 510.0


def test_max_dose_cap_applied():
    # Vincristine BSA dose exceeds the 2mg cap for a large-BSA patient (Flatdoser legacy behaviour).
    rd = make_regimen_drug("vincristine", 1.4, DoseUnitType.BSA_MG_M2, max_dose_cap_mg=2.0)
    dose = compute_single_dose(rd, PatientInputs(bsa_m2=2.2), computed_bsa=2.2)
    assert dose == 2.0  # 1.4 * 2.2 = 3.08, capped to 2.0


def test_max_dose_cap_not_applied_when_under_cap():
    rd = make_regimen_drug("vincristine", 1.4, DoseUnitType.BSA_MG_M2, max_dose_cap_mg=2.0)
    dose = compute_single_dose(rd, PatientInputs(bsa_m2=1.0), computed_bsa=1.0)
    assert dose == 1.4


def test_compute_regimen_end_to_end_with_cisplatin_splitting():
    domain = Domain(code="GYN", name_sk="Gynekologicka", name_en="Gynecologic")
    cisplatin = make_regimen_drug(
        "cisplatin", 80, DoseUnitType.BSA_MG_M2, uses_vial_splitting=True, sequence_order=1
    )
    paclitaxel = make_regimen_drug(
        "paclitaxel", 175, DoseUnitType.BSA_MG_M2, sequence_order=2, instruction_sk="v 500ml FR iv 3h"
    )
    regimen = Regimen(
        code="test-ddp-taxol",
        name_sk="Test DDP+Taxol",
        primary_domain=domain,
        cycle_length_days=21,
        status=RegimenStatus.REVIEWED,
        drugs=[cisplatin, paclitaxel],
        premedications=[RegimenPremedication(note_sk="Dexametazon 8mg iv")],
    )

    result = compute_regimen(regimen, PatientInputs(weight_kg=70, height_cm=170))

    assert result.bsa_m2 == 1.81
    assert result.premedication_lines == ["1. Dexametazon 8mg iv"]
    # cisplatin 80*1.81=144.8mg -> 2 vials of 50mg + 44.8mg remainder + manitol = 4 lines, ordinals 2-5
    cisplatin_result = result.drug_doses[0]
    assert cisplatin_result.computed_dose_mg == 144.8
    assert cisplatin_result.instruction_lines == [
        "2. Cisplatina 50mg v 500ml RR iv",
        "3. Cisplatina 50mg v 500ml RR iv",
        "4. Cisplatina 44.8 mg v 500ml RR iv",
        "5. Manitol 10% 250ml iv",
    ]
    # paclitaxel continues numbering at 6
    paclitaxel_result = result.drug_doses[1]
    assert paclitaxel_result.computed_dose_mg == round(175 * 1.81, 2)
    assert paclitaxel_result.instruction_lines[0].startswith("6. paclitaxel")
    assert result.warnings == []  # status=reviewed -> no verification warning


def test_compute_regimen_flags_needs_verification_status():
    domain = Domain(code="BRS", name_sk="Prsnik", name_en="Breast")
    drug = make_regimen_drug("docetaxel", 75, DoseUnitType.BSA_MG_M2)
    regimen = Regimen(
        code="test-doce",
        name_sk="Test Docetaxel",
        primary_domain=domain,
        status=RegimenStatus.NEEDS_VERIFICATION,
        drugs=[drug],
        premedications=[],
    )
    result = compute_regimen(regimen, PatientInputs(weight_kg=70, height_cm=170))
    assert any("needs_verification" in w for w in result.warnings)

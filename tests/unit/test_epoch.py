"""DA-EPOCH dose-level scaling (Wilson protocol), ported from ChemoThonHem.DA_EPOCH.

Etoposide/doxorubicin/cyclophosphamide scale by 1.2**(level-1); vincristine
and prednisone stay fixed regardless of dose level.
"""
from app.domain.models import Domain, DoseUnitType, Regimen, RegimenStatus
from app.engine.dosing import PatientInputs, compute_dose_level_factor, compute_regimen
from tests.unit.test_dosing import make_regimen_drug


def test_dose_level_factor_matches_wilson_protocol_table():
    # eviQ/Wilson: level 1 -> baseline, level 2 -> 120%, level 3 -> 144%, level 4 -> 172.8%
    assert compute_dose_level_factor(1) == 1.0
    assert compute_dose_level_factor(2) == 1.2
    assert compute_dose_level_factor(3) == 1.44
    assert compute_dose_level_factor(4) == 1.728


def _build_da_epoch_regimen():
    domain = Domain(code="HEM", name_sk="Hematologia", name_en="Haematology")
    etoposide = make_regimen_drug(
        "etoposide", 50, DoseUnitType.BSA_MG_M2, scales_with_dose_level=True, sequence_order=1
    )
    doxorubicin = make_regimen_drug(
        "doxorubicin", 10, DoseUnitType.BSA_MG_M2, scales_with_dose_level=True, sequence_order=2
    )
    cyclophosphamide = make_regimen_drug(
        "cyclophosphamide", 750, DoseUnitType.BSA_MG_M2, scales_with_dose_level=True, sequence_order=3
    )
    vincristine = make_regimen_drug(
        "vincristine", 0.4, DoseUnitType.BSA_MG_M2, scales_with_dose_level=False, sequence_order=4
    )
    prednisone = make_regimen_drug(
        "prednisone", 60, DoseUnitType.BSA_MG_M2, scales_with_dose_level=False, sequence_order=5
    )
    return Regimen(
        code="da-epoch",
        name_sk="DA-EPOCH",
        primary_domain=domain,
        cycle_length_days=21,
        status=RegimenStatus.REVIEWED,
        supports_dose_level_adjustment=True,
        drugs=[etoposide, doxorubicin, cyclophosphamide, vincristine, prednisone],
        premedications=[],
    )


def test_da_epoch_level_1_is_baseline():
    regimen = _build_da_epoch_regimen()
    result = compute_regimen(regimen, PatientInputs(bsa_m2=1.81, dose_level=1))
    doses = {d.drug_name: d.computed_dose_mg for d in result.drug_doses}
    assert doses["etoposide"] == round(50 * 1.81, 2)
    assert doses["vincristine"] == round(0.4 * 1.81, 2)
    assert result.warnings == []  # level 1 is baseline, no adjustment note


def test_da_epoch_level_2_scales_only_the_three_dose_adjusted_drugs():
    regimen = _build_da_epoch_regimen()
    result = compute_regimen(regimen, PatientInputs(bsa_m2=1.81, dose_level=2))
    doses = {d.drug_name: d.computed_dose_mg for d in result.drug_doses}

    assert doses["etoposide"] == round(50 * 1.2 * 1.81, 2)
    assert doses["doxorubicin"] == round(10 * 1.2 * 1.81, 2)
    assert doses["cyclophosphamide"] == round(750 * 1.2 * 1.81, 2)
    # fixed drugs unaffected by dose level
    assert doses["vincristine"] == round(0.4 * 1.81, 2)
    assert doses["prednisone"] == round(60 * 1.81, 2)
    assert any("Dose level 2" in w for w in result.warnings)

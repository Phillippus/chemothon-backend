from app.engine.bsa import bsa, calvert_carboplatin_dose_mg


def test_bsa_dubois_known_value():
    # Same formula/rounding as legacy chemo_utils.bsa; 70kg/170cm is the
    # Streamlit default in every ChemoThonXxx.py main().
    assert bsa(70, 170) == round((70**0.425) * (170**0.725) * 0.007184, 2)
    assert bsa(70, 170) == 1.81


def test_bsa_rounds_to_two_decimals():
    result = bsa(83, 178)
    assert result == round(result, 2)


def test_calvert_formula_known_value():
    # (CrCl + 25) * AUC, exactly as in chemo_utils.ChemoCBDCA
    assert calvert_carboplatin_dose_mg(60, 5) == 425.0
    assert calvert_carboplatin_dose_mg(75, 6) == 600.0


def test_calvert_formula_low_crcl():
    assert calvert_carboplatin_dose_mg(1, 2) == 52.0

"""Body surface area and carboplatin (Calvert formula) calculations.

Ported 1:1 from chemo_utils.py (bsa, ChemoCBDCA) — same DuBois formula and
rounding behaviour, so historical Streamlit results reproduce exactly.
"""


def bsa(weight_kg: float, height_cm: float) -> float:
    """DuBois body surface area (m^2), rounded to 2 decimals."""
    return round((weight_kg**0.425) * (height_cm**0.725) * 0.007184, 2)


def calvert_carboplatin_dose_mg(crcl_ml_min: float, target_auc: float) -> float:
    """Calvert formula: total carboplatin dose in mg."""
    return round((crcl_ml_min + 25) * target_auc, 2)

"""Cisplatin 50mg-vial splitting, ported 1:1 from chemo_utils.split_cisplatin.

The legacy function printed directly to the Streamlit page; here it returns
the ordered instruction lines plus the next free ordinal number, so the
caller (engine.dosing) can keep numbering subsequent drugs in the same list.
"""


def split_cisplatin_instructions(total_dose_mg: float, start_ordinal: int = 2) -> tuple[list[str], int]:
    n = start_ordinal
    remaining = round(total_dose_mg, 2)
    lines: list[str] = []

    while remaining >= 50:
        lines.append(f"{n}. Cisplatina 50mg v 500ml RR iv")
        remaining = round(remaining - 50, 2)
        n += 1

    if remaining > 0.01:
        lines.append(f"{n}. Cisplatina {remaining} mg v 500ml RR iv")
        n += 1

    lines.append(f"{n}. Manitol 10% 250ml iv")
    n += 1

    return lines, n

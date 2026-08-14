from app.engine.cisplatin import split_cisplatin_instructions


def test_exact_multiple_of_50_no_remainder_line():
    lines, next_n = split_cisplatin_instructions(150, start_ordinal=2)
    assert lines == [
        "2. Cisplatina 50mg v 500ml RR iv",
        "3. Cisplatina 50mg v 500ml RR iv",
        "4. Cisplatina 50mg v 500ml RR iv",
        "5. Manitol 10% 250ml iv",
    ]
    assert next_n == 6


def test_remainder_under_50_gets_its_own_line():
    lines, next_n = split_cisplatin_instructions(175.0, start_ordinal=2)
    assert lines == [
        "2. Cisplatina 50mg v 500ml RR iv",
        "3. Cisplatina 50mg v 500ml RR iv",
        "4. Cisplatina 50mg v 500ml RR iv",
        "5. Cisplatina 25.0 mg v 500ml RR iv",
        "6. Manitol 10% 250ml iv",
    ]
    assert next_n == 7


def test_total_dose_below_50_has_no_vial_lines():
    lines, next_n = split_cisplatin_instructions(40, start_ordinal=1)
    assert lines == [
        "1. Cisplatina 40 mg v 500ml RR iv",
        "2. Manitol 10% 250ml iv",
    ]
    assert next_n == 3


def test_negligible_remainder_below_threshold_is_dropped():
    # chemo_utils.split_cisplatin only emits a remainder line if remaining > 0.01
    lines, next_n = split_cisplatin_instructions(100.005, start_ordinal=2)
    assert lines == [
        "2. Cisplatina 50mg v 500ml RR iv",
        "3. Cisplatina 50mg v 500ml RR iv",
        "4. Manitol 10% 250ml iv",
    ]
    assert next_n == 5


def test_start_ordinal_continues_numbering_for_subsequent_drugs():
    lines, next_n = split_cisplatin_instructions(80.0, start_ordinal=5)
    # 5: 50mg vial, 6: 30mg remainder, 7: manitol -> next free ordinal is 8
    assert lines == [
        "5. Cisplatina 50mg v 500ml RR iv",
        "6. Cisplatina 30.0 mg v 500ml RR iv",
        "7. Manitol 10% 250ml iv",
    ]
    assert next_n == 8

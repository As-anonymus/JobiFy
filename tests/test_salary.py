import pytest

from jobapp.salary import parse_ctc_lpa


@pytest.mark.parametrize("text,expected", [
    ("Not disclosed", None),
    ("12-18 Lacs PA", (12, 18)),
    ("4.5-7 Lacs P.A.", (4.5, 7)),
    ("1-1.5 Cr PA", (100, 150)),
    ("15 Lacs PA", (15, 15)),
    ("₹ 8,00,000 - 12,00,000 P.A.", (8, 12)),
    ("", None),
    ("Best in industry", None),
    # monthly figures are annualised (x12) before the LPA conversion
    ("50,000 - 70,000 P.M.", (6, 8.4)),
    ("₹ 40,000 per month", (4.8, 4.8)),
    ("60000/month", (7.2, 7.2)),
    ("1-1.5 Lacs P.M.", (12, 18)),
    ("30,000 - 45,000 PM", (3.6, 5.4)),
])
def test_parse_ctc_lpa(text, expected):
    assert parse_ctc_lpa(text) == expected


def test_parse_ctc_lpa_invite_salary_forms():
    assert parse_ctc_lpa("21.0 lacs - 30.0 lacs") == (21.0, 30.0)  # miscJobDetails.salary
    assert parse_ctc_lpa("15-30 Lacs PA") == (15.0, 30.0)  # the f"{min:g}-{max:g} Lacs PA" fallback
    assert parse_ctc_lpa("16-27.5 Lacs PA") == (16.0, 27.5)
    assert parse_ctc_lpa("Not disclosed") is None

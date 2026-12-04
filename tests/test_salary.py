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
])
def test_parse_ctc_lpa(text, expected):
    assert parse_ctc_lpa(text) == expected

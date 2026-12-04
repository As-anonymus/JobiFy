from __future__ import annotations

import re

_NUM = re.compile(r"\d+(?:\.\d+)?")
# "P.M.", "PM", "per month", "/month", "monthly"
_MONTHLY = re.compile(r"\bp\.?\s?m\b\.?|per\s+month|/\s*month|\bmonthly\b")


def parse_ctc_lpa(text: str) -> tuple[float, float] | None:
    """Parse a Naukri salary label into a (min, max) range in lakhs per annum.

    Returns None when the label has no usable figure ("Not disclosed", "Best in industry").
    """
    cleaned = text.replace(",", "")
    numbers = [float(n) for n in _NUM.findall(cleaned)]
    if not numbers:
        return None
    lowered = cleaned.lower()
    if re.search(r"\b(cr|crore)s?\b", lowered):
        factor = 100.0
    elif re.search(r"lac|lakh|lpa", lowered):
        factor = 1.0
    elif max(numbers) >= 10_000:
        factor = 1 / 100_000
    else:
        return None
    if _MONTHLY.search(lowered):
        factor *= 12
    lo, hi = numbers[0], numbers[-1]
    lo, hi = sorted((lo * factor, hi * factor))
    return (_clean(lo), _clean(hi))


def _clean(value: float) -> float:
    return round(value, 4)

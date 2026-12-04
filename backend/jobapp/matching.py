from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from jobapp.portals.base import JobPosting
from jobapp.salary import parse_ctc_lpa


@dataclass(frozen=True)
class ProfileSpec:
    id: int | None
    name: str
    keywords: tuple[str, ...] = ()
    block_words: tuple[str, ...] = ()
    locations: tuple[str, ...] = ()
    work_modes: tuple[str, ...] = ()
    job_types: tuple[str, ...] = ()
    company_types: tuple[str, ...] = ()
    skip_companies: tuple[str, ...] = ()
    exp_min: int | None = None
    exp_max: int | None = None
    posted_within_days: int = 3
    min_score: int = 40
    min_ctc_lpa: int | None = None


@dataclass(frozen=True)
class MatchResult:
    score: int
    matched_keywords: tuple[str, ...]


def _has_word(text: str, word: str) -> bool:
    return re.search(r"(?<!\w)" + re.escape(word) + r"(?!\w)", text, re.I) is not None


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def _allowed(value: str | None, allowed: tuple[str, ...]) -> bool:
    if not value or not allowed:
        return True
    return value.lower() in {a.lower() for a in allowed}


COMPANY_TYPE_LABELS = frozenset({"foreign mnc", "indian mnc", "corporate", "startup", "others"})


def is_stray_location(loc: str) -> bool:
    """A location entry that is really a company type or a "city - mode" fragment."""
    return " - " in loc or loc.strip().lower() in COMPANY_TYPE_LABELS


def _location_ok(posting: JobPosting, locations: tuple[str, ...]) -> bool:
    locations = tuple(loc for loc in locations if not is_stray_location(loc))
    if not locations:
        return True
    lowered = [loc.lower() for loc in locations]
    if posting.work_mode and posting.work_mode.lower() == "remote" and "remote" in lowered:
        return True
    text = posting.location_text.lower()
    if not text.strip():
        return True
    return any(loc != "remote" and loc in text for loc in lowered)


def _experience_ok(posting: JobPosting, profile: ProfileSpec) -> bool:
    if posting.exp_min is None and posting.exp_max is None:
        return True
    if profile.exp_min is None and profile.exp_max is None:
        return True
    # A missing bound on either side is open-ended.
    p_lo = posting.exp_min if posting.exp_min is not None else float("-inf")
    p_hi = posting.exp_max if posting.exp_max is not None else float("inf")
    f_lo = profile.exp_min if profile.exp_min is not None else float("-inf")
    f_hi = profile.exp_max if profile.exp_max is not None else float("inf")
    return p_lo <= f_hi and f_lo <= p_hi


def evaluate(posting: JobPosting, profile: ProfileSpec, now: datetime) -> MatchResult | None:
    if any(_has_word(posting.title, w) for w in profile.block_words if w.strip()):
        return None

    company = _norm(posting.company)
    if any(s_norm and s_norm in company for s_norm in map(_norm, profile.skip_companies)):
        return None

    if posting.posted_at is not None and posting.posted_at < now - timedelta(days=profile.posted_within_days):
        return None

    if not _allowed(posting.work_mode, profile.work_modes):
        return None
    if not _allowed(posting.job_type, profile.job_types):
        return None
    if not _allowed(posting.company_type, profile.company_types):
        return None
    if not _location_ok(posting, profile.locations):
        return None
    if not _experience_ok(posting, profile):
        return None
    if profile.min_ctc_lpa is not None:
        ctc = parse_ctc_lpa(posting.salary_text)
        if ctc is not None and ctc[1] < profile.min_ctc_lpa:
            return None

    haystack = "\n".join([posting.title, *posting.skills, posting.description])
    matched = tuple(k for k in profile.keywords if k.strip() and _has_word(haystack, k))
    score = min(100, round(100 * len(matched) / min(len(profile.keywords), 5))) if profile.keywords else 100
    if score < profile.min_score:
        return None
    return MatchResult(score=score, matched_keywords=matched)

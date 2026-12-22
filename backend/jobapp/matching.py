from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta

from jobapp.skills import skill_names
from jobapp.portals.text import exp_from_text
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


# Groups of names Naukri and users use interchangeably for the same city.
CITY_ALIAS_GROUPS: tuple[frozenset[str], ...] = (
    frozenset({"bangalore", "bengaluru", "bengalore"}),
    frozenset({"gurgaon", "gurugram"}),
    frozenset({"mumbai", "bombay"}),
    frozenset({"delhi", "new delhi", "delhi / ncr", "ncr"}),
    frozenset({"chennai", "madras"}),
    frozenset({"kolkata", "calcutta"}),
    frozenset({"hyderabad", "secunderabad"}),
    frozenset({"noida", "greater noida"}),
    frozenset({"thiruvananthapuram", "trivandrum"}),
    frozenset({"kochi", "cochin"}),
    frozenset({"mysore", "mysuru"}),
    frozenset({"vadodara", "baroda"}),
)


def _city_names(loc: str) -> frozenset[str]:
    loc = loc.strip().lower()
    for group in CITY_ALIAS_GROUPS:
        if loc in group:
            return group
    return frozenset({loc})


# A location that says the job is remote: "Work From Home" (also beside a city, as Instahyre lists it) or only
# "Remote" / "Remote - India". "Remote, US" is not one.
_WFH = re.compile(r"\b(?:work from home|wfh)\b", re.I)
_REMOTE_TEXT = re.compile(r"(?:remote|work from home|wfh|anywhere in india)(?:[\s,()/-]*(?:india|remote|wfh))*[\s)]*", re.I)


def is_remote_text(text: str) -> bool:
    return _WFH.search(text) is not None or _REMOTE_TEXT.fullmatch(text.strip()) is not None


_MANY_LOCATIONS = re.compile(r"\d+ locations?")


def _location_ok(posting: JobPosting, locations: tuple[str, ...]) -> bool:
    locations = tuple(loc for loc in locations if not is_stray_location(loc))
    if not locations:
        return True
    lowered = [loc.lower() for loc in locations]
    if "remote" in lowered and ((posting.work_mode or "").lower() == "remote" or is_remote_text(posting.location_text)):
        return True
    text = posting.location_text.lower()
    if not text.strip() or _MANY_LOCATIONS.fullmatch(text.strip()):
        return True  # no location, or Workday's "2 Locations": unknown, not a mismatch
    return any(loc != "remote" and any(_has_word(text, name) for name in _city_names(loc)) for loc in lowered)


def posting_experience(posting: JobPosting) -> tuple[int | None, int | None]:
    """The job's experience range: the portal's own, raised to what the description asks for when
    that is higher (LinkedIn and careers pages give no range at all; some Naukri ranges understate)."""
    lo, hi = posting.exp_min, posting.exp_max
    d_lo, d_hi = exp_from_text(posting.description)
    if d_lo is None:
        return lo, hi
    if lo is None and hi is None:
        return d_lo, d_hi
    if lo is None or d_lo > lo:  # the description asks for more: its range stands
        if d_hi is not None:
            return d_lo, d_hi
        return d_lo, hi if hi is not None and hi >= d_lo else None
    return lo, hi


def _experience_ok(posting: JobPosting, profile: ProfileSpec) -> bool:
    if profile.exp_min is None and profile.exp_max is None:
        return True
    lo, hi = posting_experience(posting)
    if lo is None and hi is None:
        return True
    # A missing bound on either side is open-ended.
    p_lo = lo if lo is not None else float("-inf")
    p_hi = hi if hi is not None else float("inf")
    f_lo = profile.exp_min if profile.exp_min is not None else float("-inf")
    f_hi = profile.exp_max if profile.exp_max is not None else float("inf")
    return p_lo <= f_hi and f_lo <= p_hi


def is_blocked(posting: JobPosting, profile: ProfileSpec) -> bool:
    """A block word in the title, or a skipped company."""
    if any(_has_word(posting.title, w) for w in profile.block_words if w.strip()):
        return True
    company = _norm(posting.company)
    return any(s_norm and s_norm in company for s_norm in map(_norm, profile.skip_companies))


def _ctc_ok(posting: JobPosting, profile: ProfileSpec) -> bool:
    """Not disclosed (unparseable) salary passes."""
    if profile.min_ctc_lpa is None:
        return True
    ctc = parse_ctc_lpa(posting.salary_text)
    return ctc is None or ctc[1] >= profile.min_ctc_lpa


def evaluate_hard_rules(posting: JobPosting, profile: ProfileSpec) -> MatchResult | None:
    """For recruiter invites: block words, skip companies, location and min CTC only. No keywords,
    recency, mode or experience checks: the recruiter chose this job for the owner."""
    if is_blocked(posting, profile) or not _location_ok(posting, profile.locations) or not _ctc_ok(posting, profile):
        return None
    return MatchResult(score=100, matched_keywords=())


def _score(posting: JobPosting, profile: ProfileSpec) -> MatchResult:
    haystack = "\n".join([posting.title, *posting.skills, posting.description])
    matched = tuple(k for k in profile.keywords
                    if k.strip() and any(_has_word(haystack, n) for n in skill_names(k.strip())))
    score = min(100, round(100 * len(matched) / min(len(profile.keywords), 5))) if profile.keywords else 100
    return MatchResult(score=score, matched_keywords=matched)


def failed_rules(posting: JobPosting, profile: ProfileSpec, now: datetime) -> Iterator[str]:
    """Every rule the job fails, except the block list and the keyword minimum, in the order they are reported."""
    if posting.posted_at is not None and posting.posted_at < now - timedelta(days=profile.posted_within_days):
        yield "too_old"
    if not _allowed(posting.work_mode, profile.work_modes):
        yield "work_mode"
    if not _allowed(posting.job_type, profile.job_types):
        yield "job_type"
    if not _allowed(posting.company_type, profile.company_types):
        yield "company_type"
    if not _location_ok(posting, profile.locations):
        yield "location"
    if not _experience_ok(posting, profile):
        yield "experience"
    if not _ctc_ok(posting, profile):
        yield "salary"


def reject_reason(posting: JobPosting, profile: ProfileSpec, now: datetime,
                  check_score: bool = True) -> str | None:
    """Why the job fails the profile, or None when it matches. `check_score=False`: every rule but
    the keyword minimum, for a job whose text comes later."""
    if is_blocked(posting, profile):
        return "blocked"
    failed = next(failed_rules(posting, profile, now), None)
    if failed is not None:
        return failed
    if check_score and _score(posting, profile).score < profile.min_score:
        return "keywords"
    return None


def evaluate(posting: JobPosting, profile: ProfileSpec, now: datetime,
             check_score: bool = True) -> MatchResult | None:
    if reject_reason(posting, profile, now, check_score) is not None:
        return None
    return _score(posting, profile)

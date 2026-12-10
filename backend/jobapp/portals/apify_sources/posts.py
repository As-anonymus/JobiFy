"""LinkedIn hiring posts via the harvestapi~linkedin-post-search actor.

Input names come from the actor's published input schema (build 0.0.118): searchQueries, maxPosts,
postedLimit ("24h"), sortBy ("date"). Output names (id, linkedinUrl, content, author, postedAt.date)
are from its README and unverified against a live run. All of them live in this file."""
from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from jobapp.apify import ApifyClient
from jobapp.matching import ProfileSpec
from jobapp.portals.base import InviteInfo, JobPosting, external_kind
from jobapp.timeutil import now_utc

from .base import ApifySource, items_only, parse_posted, search_keywords, text_field

PORTAL = "linkedin_posts"
FOUND_VIA = "linkedin_post"
DEFAULT_KEYWORD = "software engineer"
MAX_AGE_DAYS = 3
MAX_TITLE = 80
MAX_MESSAGE = 2000

_HIRING = re.compile(
    r"(?<!\w)(we(?:'|’)?re hiring|we are hiring|i am hiring|i(?:'|’)m hiring|#hiringnow|is hiring|are hiring|now hiring|hiring (?:for|a|an)\b|#hiring|"
    r"hiring:|we(?:'|’)?re looking for|we are looking for|looking for (?:a|an)\b|opening for|"
    r"openings? (?:for|in)|vacanc(?:y|ies)|join our team|send (?:your )?(?:cv|resume|résumé))", re.I)
_SEEKER = re.compile(
    r"(#opentowork|\bopen to work\b|\bactively looking\b|open for opportunities|"
    r"looking for (?:a|an) (?:job|role|position|opportunity|referral)|"
    r"(?:i am|i'm|i’m) (?:currently )?(?:looking|seeking|searching)"
    r"|looking for (?:a )?new (?:role|opportunit|job|position|chapter)|seeking (?:a )?new)", re.I)
_STRONG_HIRING = re.compile(
    r"(we(?:'|’)?re hiring|we are hiring|i am hiring|i(?:'|’)m hiring|is hiring|now hiring|#hiring|#hiringnow)", re.I)
_ROLE = re.compile(
    r"(?:hiring|looking for|opening for|vacancy for)\s*[:\-]?\s*(?:(?:an?|the|for)\s+)*([^\n.!,;|#@:()]+)", re.I)
_ROLE_STOP = re.compile(r"\s+(?:in|at|with|to|for|who|—|-)\s+.*$", re.I)
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")
_URL = re.compile(r"https?://[^\s<>\"']+")


def classify_post(text: str) -> bool:
    """True for a hiring post: hiring signals present, and no seeker signal (unless it says "we're hiring")."""
    if not text or not text.strip():
        return False
    if _SEEKER.search(text) and not _STRONG_HIRING.search(text):
        return False
    return bool(_HIRING.search(text))


def _role(text: str) -> str:
    m = _ROLE.search(text)
    if m:
        role = _ROLE_STOP.sub("", m.group(1)).strip(" -–—:")
        if len(role) >= 3:
            return role[:MAX_TITLE]
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    return first[:MAX_TITLE]


def _links(text: str) -> list[str]:
    return [u.rstrip(".,;:!?)]}>") for u in _URL.findall(text)]


def _company(item: dict) -> str:
    author = item.get("author")
    if not isinstance(author, dict):
        return ""
    name, info = text_field(author, "name"), text_field(author, "info")
    if text_field(author, "type").lower() == "company":
        return name
    m = re.search(r"\bat\s+([^|,\n]+)", info, re.I)
    return m.group(1).strip() if m else ""


def extract_post(item: dict, now: datetime, max_age_days: int) -> JobPosting | None:
    text = text_field(item, "content")
    if not classify_post(text):
        return None
    post_url = text_field(item, "linkedinUrl")
    if not post_url.startswith(("https://", "http://")):
        return None
    posted = item.get("postedAt")
    posted_at = parse_posted(posted.get("date") if isinstance(posted, dict) else posted)
    if posted_at is not None and now - posted_at > timedelta(days=max_age_days):
        return None
    links = [u for u in _links(text) if "linkedin.com" not in u.lower()]
    emails = _EMAIL.findall(text)
    workday = next((u for u in links if external_kind(u) == "workday"), None)
    message = text[:MAX_MESSAGE]
    if emails:
        invite = InviteInfo("mail", FOUND_VIA, None, message, emails[0], None)
        external = workday or (links[0] if links else post_url)
    elif workday:
        invite = InviteInfo("direct", FOUND_VIA, None, message, None, None)
        external = workday
    else:
        form = links[0] if links else post_url
        invite = InviteInfo("form", FOUND_VIA, form, message, None, None)
        external = form
    return JobPosting(
        portal=PORTAL,
        portal_job_id=text_field(item, "id") or post_url,
        title=_role(text),
        company=_company(item),
        url=post_url,
        posted_at=posted_at,
        description=text,
        invite=invite,
        found_via=FOUND_VIA,
        external_url=external,
    )


class LinkedInPostsSource(ApifySource):
    def __init__(self, client: ApifyClient, session_factory: Callable[[], Session],
                 clock: Callable[[], datetime] = now_utc):
        super().__init__(PORTAL, client, session_factory, clock)

    def build_input(self, profile: ProfileSpec, turn: int) -> dict:
        keywords = search_keywords(profile) or [DEFAULT_KEYWORD]
        return {
            "searchQueries": [f"{keywords[turn % len(keywords)]} hiring"],
            "sortBy": "date",
            "postedLimit": "24h",
            "maxPosts": self.spec.max_items,
        }

    def to_postings(self, items: list[dict]) -> list[JobPosting]:
        now = self._clock()
        posts = (extract_post(i, now, MAX_AGE_DAYS) for i in items_only(items))
        return [p for p in posts if p is not None]

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Literal, Protocol
from urllib.parse import urlparse

if TYPE_CHECKING:
    from jobapp.answers import AnswerBank, Question
    from jobapp.models import Job
    from jobapp.matching import ProfileSpec


@dataclass(frozen=True)
class InviteInfo:
    kind: Literal["direct", "form", "mail"]
    source: str  # e.g. "nvite" or "pro"
    form_url: str | None
    message: str  # the recruiter's text with tags stripped
    reply_to: str | None
    mail_id: str | None = None  # Naukri inbox mail id: how the apply finds the invite card


@dataclass(frozen=True)
class JobPosting:
    portal: str
    portal_job_id: str
    title: str
    company: str
    url: str
    posted_at: datetime | None
    location_text: str = ""
    work_mode: str | None = None
    job_type: str | None = None
    company_type: str | None = None
    exp_min: int | None = None
    exp_max: int | None = None
    salary_text: str = ""
    skills: tuple[str, ...] = ()
    description: str = ""
    invite: InviteInfo | None = None
    # Where the scan found it: "search", "invite", or a Naukri Recommended Jobs tab ("reco_*").
    found_via: str = "search"
    # Set by sources whose search result already names the apply link (Apify sources); their
    # fetch_details hands it on as JobDetail.external_url. None for the browser portals.
    external_url: str | None = None
    # The employer's AmbitionBox rating as the portal shows it (Naukri), with its review count and page.
    rating: float | None = None
    rating_count: int | None = None
    rating_url: str | None = None


@dataclass(frozen=True)
class JobDetail:
    description: str
    emails: tuple[str, ...] = ()
    external_url: str | None = None
    # False when the detail page could not be read and the search text stands in: external_url is
    # then unknown (it may be a company-site job), so the job is never auto-queued.
    complete: bool = True


LINKEDIN_NEEDS_LOGIN_MESSAGE = "LinkedIn needs you to sign in or verify \u2014 open the app's LinkedIn window"
# Submit was clicked but LinkedIn never showed its "sent" confirmation: the application may well have gone
# out, so it counts toward the daily cap and is never retried automatically.
SUBMIT_UNCONFIRMED = "Submitted \u2014 no confirmation seen; check LinkedIn's Applied jobs"


class PortalNeedsLogin(Exception):
    pass


class PortalChallenge(PortalNeedsLogin):
    """A CAPTCHA, OTP, checkpoint or "browser not secure" page. Outside a take-over it is a login wall
    like any other; in a take-over the owner solves it and the adapter only checks for a confirmation."""


class PortalError(Exception):
    pass


class PortalOffline(PortalError):
    """This computer lost its connection: nothing is wrong with the site."""


class PortalAdapter(Protocol):
    name: str

    async def discover(self, profile: "ProfileSpec") -> list[JobPosting]: ...

    async def fetch_details(self, posting: JobPosting) -> JobDetail: ...


@dataclass(frozen=True)
class ApplyResult:
    outcome: Literal["applied", "needs_answer", "failed"]
    questions: tuple[Question, ...] = ()
    reason: str = ""
    screenshot: bytes | None = None
    used_entry_ids: tuple[int, ...] = ()
    # Page HTML on failed / needs_answer (scripts stripped, password values blanked): local debugging only.
    page_html: str | None = None
    # A failed result that found the job has no Easy Apply: where its Apply button leads. The queue
    # moves the job to that site (Workday: the Workday queue; anything else: a company-site job).
    external_url: str | None = None
    # A failed result that found the employer closed the job: the queue skips it (portals/closed.py).
    closed: bool = False


class ApplyingAdapter(PortalAdapter, Protocol):
    async def apply(self, job: Job, bank: AnswerBank) -> ApplyResult: ...


def supports_apply(adapter: object) -> bool:
    return hasattr(adapter, "apply")


# Apply links another portal's robot takes over (Job.external_kind values with their own queue).
HANDOFF_KINDS = ("workday", "greenhouse")


def external_kind(url: str | None) -> str | None:
    if not url:
        return None
    from jobapp.portals.greenhouse.urls import parse_job_url

    host = (urlparse(url).hostname or "").lower()
    if host == "myworkdayjobs.com" or host.endswith(".myworkdayjobs.com"):
        return "workday"
    return "greenhouse" if parse_job_url(url) is not None else "other"


FOUND_VIA_LABELS = {
    "search": "Search",
    "invite": "Invite",
    "reco_apply": "Based on applies",
    "reco_handpicked": "Handpicked",
    "reco_profile": "Profile match",
    "reco_preference": "Preferences match",
    "reco_similar": "You might like",
    "reco_other": "Recommended",
    "reco_neo": "Neo picks",
    "linkedin_post": "LinkedIn post",
    "recruiter_email": "Recruiter email",
}


def found_via_label(key: str | None) -> str:
    """The card label for a job's source; rows stored before sources existed (NULL) are search."""
    if not key:
        return FOUND_VIA_LABELS["search"]
    if key in FOUND_VIA_LABELS:
        return FOUND_VIA_LABELS[key]
    return FOUND_VIA_LABELS["reco_other" if key.startswith("reco_") else "search"]


def apply_portal(job: Job) -> str:
    """The portal whose queue, adapter, cap and hours apply this job: a Naukri job that redirects
    to a Workday careers site is applied by the Workday adapter (Greenhouse likewise)."""
    return job.external_kind if job.external_kind in HANDOFF_KINDS else job.portal


SOURCE_LABELS = {"linkedin": "LinkedIn", "careers": "Company careers", "linkedin_posts": "LinkedIn post", "indeed": "Indeed"}
# The portals whose jobs the apply queue can work (an adapter with `apply`); every other portal's
# jobs are applied by the owner on the site.
APPLY_PORTALS = ("naukri", "workday", "greenhouse", "instahyre")


def is_linkedin_url(url: str | None) -> bool:
    host = (urlparse(url or "").hostname or "").lower()
    return host == "linkedin.com" or host.endswith(".linkedin.com")


def can_queue(job: Job) -> bool:
    """True when an apply adapter handles this job: a native Naukri job, a Workday job, a job
    handed off to Workday, or a LinkedIn job on linkedin.com (an Easy Apply candidate). A source job
    (LinkedIn, careers, post) with any other link never is."""
    if job.external_kind in HANDOFF_KINDS:
        return True
    if job.portal == "linkedin":
        return is_linkedin_url(job.external_url)
    return job.portal in APPLY_PORTALS


_HANDOFF_LABELS = {"workday": "Workday", "greenhouse": "Greenhouse"}


def portal_label(job: Job) -> str:
    to = _HANDOFF_LABELS.get(job.external_kind or "")
    if job.portal in SOURCE_LABELS:
        base = SOURCE_LABELS[job.portal]
        return f"{base} \u2192 {to}" if to else base
    if job.portal == "naukri" and to:
        return f"Naukri \u2192 {to}"
    if job.portal == "naukri" and job.external_kind is not None:
        return "Naukri \u2192 company site"
    return job.portal.capitalize()


def routed_to(portal: str):
    """SQL clause: the jobs the portal's apply queue handles (see apply_portal)."""
    from sqlalchemy import and_, or_

    from jobapp.models import Job as JobRow

    if portal in HANDOFF_KINDS:
        return or_(JobRow.portal == portal, JobRow.external_kind == portal)
    return and_(JobRow.portal == portal,
                or_(JobRow.external_kind.is_(None), JobRow.external_kind.not_in(HANDOFF_KINDS)))

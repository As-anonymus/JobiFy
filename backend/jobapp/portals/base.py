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


@dataclass(frozen=True)
class JobDetail:
    description: str
    emails: tuple[str, ...] = ()
    external_url: str | None = None
    # False when the detail page could not be read and the search text stands in: external_url is
    # then unknown (it may be a company-site job), so the job is never auto-queued.
    complete: bool = True


class PortalNeedsLogin(Exception):
    pass


class PortalError(Exception):
    pass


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


class ApplyingAdapter(PortalAdapter, Protocol):
    async def apply(self, job: Job, bank: AnswerBank) -> ApplyResult: ...


def supports_apply(adapter: object) -> bool:
    return hasattr(adapter, "apply")


def external_kind(url: str | None) -> str | None:
    if not url:
        return None
    host = (urlparse(url).hostname or "").lower()
    return "workday" if (host == "myworkdayjobs.com" or host.endswith(".myworkdayjobs.com")) else "other"


FOUND_VIA_LABELS = {
    "search": "Search",
    "invite": "Invite",
    "reco_apply": "Based on applies",
    "reco_handpicked": "Handpicked",
    "reco_profile": "Profile match",
    "reco_preference": "Preferences match",
    "reco_similar": "You might like",
    "reco_other": "Recommended",
    "linkedin_post": "LinkedIn post",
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
    to a Workday careers site is applied by the Workday adapter."""
    return "workday" if job.external_kind == "workday" else job.portal


SOURCE_LABELS = {"linkedin": "LinkedIn", "careers": "Company careers", "linkedin_posts": "LinkedIn post"}
# The portals whose jobs the apply queue can work (an adapter with `apply`); every other portal's
# jobs are applied by the owner on the site.
APPLY_PORTALS = ("naukri", "workday")


def can_queue(job: Job) -> bool:
    """True when an apply adapter handles this job: a native Naukri job, a Workday job, or a job
    handed off to Workday. A source job (LinkedIn, careers, post) with any other link never is."""
    return apply_portal(job) in APPLY_PORTALS and (
        job.portal in APPLY_PORTALS or job.external_kind == "workday")


def portal_label(job: Job) -> str:
    if job.portal in SOURCE_LABELS:
        base = SOURCE_LABELS[job.portal]
        return f"{base} \u2192 Workday" if job.external_kind == "workday" else base
    if job.portal == "naukri" and job.external_kind == "workday":
        return "Naukri \u2192 Workday"
    if job.portal == "naukri" and job.external_kind is not None:
        return "Naukri \u2192 company site"
    return job.portal.capitalize()


def routed_to(portal: str):
    """SQL clause: the jobs the portal's apply queue handles (see apply_portal)."""
    from sqlalchemy import and_, or_

    from jobapp.models import Job as JobRow

    if portal == "workday":
        return or_(JobRow.portal == "workday", JobRow.external_kind == "workday")
    return and_(JobRow.portal == portal, or_(JobRow.external_kind.is_(None), JobRow.external_kind != "workday"))

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Protocol
from urllib.parse import urlparse

if TYPE_CHECKING:
    from jobapp.matching import ProfileSpec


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


@dataclass(frozen=True)
class JobDetail:
    description: str
    emails: tuple[str, ...] = ()
    external_url: str | None = None


class PortalNeedsLogin(Exception):
    pass


class PortalError(Exception):
    pass


class PortalAdapter(Protocol):
    name: str

    async def discover(self, profile: "ProfileSpec") -> list[JobPosting]: ...

    async def fetch_details(self, posting: JobPosting) -> JobDetail: ...


def external_kind(url: str | None) -> str | None:
    if not url:
        return None
    host = (urlparse(url).hostname or "").lower()
    return "workday" if (host == "myworkdayjobs.com" or host.endswith(".myworkdayjobs.com")) else "other"

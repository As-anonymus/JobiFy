from __future__ import annotations

import re
from datetime import datetime, timedelta

from jobapp.models import WorkdayCompany
from jobapp.portals.base import JobDetail, JobPosting
from jobapp.portals.text import strip_html

_REQ_ID = re.compile(r"^[A-Za-z]{0,4}-?\d{3,}$")
_DAYS_AGO = re.compile(r"^posted\s+(\d+)\+?\s+days?\s+ago$", re.I)


def parse_posted_on(text: str, now: datetime) -> datetime | None:
    s = (text or "").strip().lower()
    if s == "posted today":
        return now
    if s == "posted yesterday":
        return now - timedelta(days=1)
    m = _DAYS_AGO.match(s)
    return now - timedelta(days=int(m.group(1))) if m else None


def _req_id(item: dict) -> str:
    for field in item.get("bulletFields") or []:
        if isinstance(field, str) and _REQ_ID.match(field.strip()):
            return field.strip()
    slug = (item.get("externalPath") or "").rstrip("/").rsplit("/", 1)[-1]
    # Slugs look like <Title>_<ReqId>; the title part can change, the id part cannot.
    return slug.rsplit("_", 1)[-1]


def parse_jobs(company: WorkdayCompany, body: dict, now: datetime) -> list[JobPosting]:
    base = f"https://{company.host}"
    out: list[JobPosting] = []
    for item in body.get("jobPostings") or []:
        path = item.get("externalPath")
        req = _req_id(item)
        if not path or not req or not item.get("title"):
            continue
        out.append(JobPosting(
            portal="workday",
            portal_job_id=f"{company.tenant}:{req}",
            title=item["title"],
            company=company.name,
            url=f"{base}/en-US/{company.site}{path}",
            posted_at=parse_posted_on(item.get("postedOn") or "", now),
            location_text=item.get("locationsText") or "",
        ))
    return out


def parse_detail(body: dict) -> JobDetail:
    info = body.get("jobPostingInfo") or {}
    return JobDetail(description=strip_html(info.get("jobDescription") or ""), external_url=None, complete=True)

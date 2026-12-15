"""Instahyre's JSON, as its own pages load it (observed live 2026-12-15): the signed-in "matching" feed
(Instahyre's picks for the owner's profile) and a job's public detail."""
from __future__ import annotations

import re
from dataclasses import replace

from jobapp.portals.base import JobPosting
from jobapp.portals.text import strip_html

BASE = "https://www.instahyre.com"
MATCHING_PAGE = f"{BASE}/candidate/opportunities/?matching=true"
FEED_PAGE_SIZE = 10
# The request the job page's "Apply now" sends (POST, body {"job_id", "is_interested": true, ...}).
APPLY_MARKER = "/candidate_matching/apply"
_JOB_ID = re.compile(r"/job-(\d+)-")


def feed_path(offset: int) -> str:
    """The matching feed with no filters, as the opportunities page asks for it."""
    return ("/api/v1/candidate_opportunities/candidate_matching?companies=&company_size=&industry_type="
            "&interest_facet=0&job_categories=&job_functions=&job_type=&location="
            f"&limit={FEED_PAGE_SIZE}&offset={offset}")


def detail_path(job_id: str) -> str:
    return f"/api/v1/employer_public_jobs/{job_id}"


def job_id_from_url(url: str) -> str | None:
    m = _JOB_ID.search(url or "")
    return m.group(1) if m else None


def _locations(value) -> str:
    if isinstance(value, list):
        return ", ".join(str(v).strip() for v in value if str(v).strip())
    return str(value or "").strip()


def parse_feed(body) -> tuple[list[JobPosting], str | None]:
    """The page's active jobs and the path of the next page (None on the last)."""
    if not isinstance(body, dict) or not isinstance(body.get("objects"), list):
        return [], None
    out = []
    for o in body["objects"]:
        job = o.get("job") if isinstance(o, dict) and isinstance(o.get("job"), dict) else {}
        employer = o.get("employer") if isinstance(o.get("employer"), dict) else {}
        job_id, title = str(job.get("id") or ""), str(job.get("title") or job.get("candidate_title") or "").strip()
        company = str(employer.get("company_name") or job.get("hiring_company_name") or "").strip()
        path = str(job.get("opportunity_url") or "")
        if not (job_id.isdigit() and title and company and path.startswith("/")) or job.get("is_active") is False:
            continue
        keywords = job.get("keywords") if isinstance(job.get("keywords"), list) else []
        out.append(JobPosting(
            portal="instahyre", portal_job_id=job_id, title=title, company=company, url=BASE + path,
            posted_at=None,  # the feed gives no date: Instahyre lists only open jobs
            location_text=_locations(job.get("locations")),
            skills=tuple(str(k).strip() for k in keywords if str(k).strip())[:30],
            description=str(employer.get("instahyre_note_short") or ""),
            found_via="reco_profile",
        ))
    meta = body.get("meta") if isinstance(body.get("meta"), dict) else {}
    nxt = meta.get("next")
    return out, nxt if isinstance(nxt, str) and nxt.startswith("/") else None


def with_detail(posting: JobPosting, body) -> JobPosting:
    """The posting with the job's own text and experience range from its detail."""
    if not isinstance(body, dict):
        return posting
    lo, hi = body.get("workex_min"), body.get("workex_max")
    text = strip_html(str(body.get("description") or ""))
    return replace(posting,
                   description=text or posting.description,
                   location_text=_locations(body.get("locations")) or posting.location_text,
                   exp_min=lo if isinstance(lo, int) else posting.exp_min,
                   exp_max=hi if isinstance(hi, int) else posting.exp_max)

"""Naukri JSON -> portal dataclasses. All Naukri field names live in this file."""
import re
from datetime import datetime, timezone

from jobapp.portals.base import JobDetail, JobPosting
from jobapp.portals.text import extract_emails, parse_exp_range, parse_work_mode, strip_html

BASE_URL = "https://www.naukri.com"
_CONTRACT_RE = re.compile(r"\b(?:contract|contractual|c2h)\b", re.IGNORECASE)


def _job_type(title: str, description: str) -> str:
    """Naukri has no contract filter; infer from the text, defaulting to full_time (the schema JobType value)."""
    return "contract" if _CONTRACT_RE.search(f"{title}\n{description}") else "full_time"


def _years(value) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _placeholder(item: dict, kind: str) -> str:
    for ph in item.get("placeholders") or []:
        if ph.get("type") == kind:
            return ph.get("label") or ""
    return ""


def _text(value) -> str | None:
    """Accept only str or int (not bool) for identifying fields."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return None
    return str(value)


def _parse_item(item: dict) -> JobPosting | None:
    job_id, title, company = (_text(item.get(k)) for k in ("jobId", "title", "companyName"))
    url = item.get("jdURL")
    if not (job_id and title and company and url):
        return None
    if not isinstance(url, str):
        return None
    if not url.startswith(("http://", "https://")):
        url = f"{BASE_URL}/{url.lstrip('/')}"
    created = item.get("createdDate")
    try:
        posted_at = datetime.fromtimestamp(int(created) / 1000, tz=timezone.utc) if created else None
    except (TypeError, ValueError, OverflowError, OSError):
        return None
    location = _placeholder(item, "location")
    exp_min, exp_max = parse_exp_range(_placeholder(item, "experience"))
    if exp_min is None:  # fall back to the numeric fields
        exp_min, exp_max = _years(item.get("minimumExperience")), _years(item.get("maximumExperience"))
    skills = tuple(s.strip() for s in (item.get("tagsAndSkills") or "").split(",") if s.strip())
    description = strip_html(item.get("jobDescription") or "")
    return JobPosting(
        portal="naukri",
        portal_job_id=job_id,
        title=title,
        company=company,
        url=url,
        posted_at=posted_at,
        location_text=location,
        work_mode=parse_work_mode(location),
        job_type=_job_type(title, description),
        exp_min=exp_min,
        exp_max=exp_max,
        salary_text=_placeholder(item, "salary"),
        skills=skills,
        description=description,
        **_rating(item),
    )


def _rating(item: dict) -> dict:
    """The AmbitionBox rating Naukri attaches to a job (ambitionBoxData), or nothing when absent/odd."""
    box = item.get("ambitionBoxData")
    if not isinstance(box, dict):
        return {}
    try:
        rating = float(box.get("AggregateRating"))
    except (TypeError, ValueError):
        return {}
    if not 0 < rating <= 5:
        return {}
    count = box.get("ReviewsCount")
    count = count if isinstance(count, int) and not isinstance(count, bool) and count >= 0 else None
    url = box.get("Url")
    url = url.split("?", 1)[0] if isinstance(url, str) and url.startswith("https://www.ambitionbox.com/") else None
    return {"rating": round(rating, 1), "rating_count": count, "rating_url": url}


def parse_search_response(data: dict) -> tuple[list[JobPosting], int]:
    postings: list[JobPosting] = []
    skipped = 0
    for item in data.get("jobDetails") or []:
        try:
            posting = _parse_item(item) if isinstance(item, dict) else None
        except Exception:  # one oddly shaped item must not abort the scan
            posting = None
        if posting is None:
            skipped += 1
        else:
            postings.append(posting)
    return postings, skipped


def parse_neo_response(data: dict) -> list[JobPosting]:
    """Jobs from a Neo agent response (data.data.jobList), skipping ones already applied to. Other agent
    messages (greetings, questions) carry no jobList and give an empty list."""
    try:
        items = data["data"]["data"]["jobList"]
    except (KeyError, TypeError):
        return []
    if not isinstance(items, list):
        return []
    out = []
    for item in items:
        if not isinstance(item, dict) or item.get("isApplied") or item.get("applied"):
            continue
        posting = _parse_item(item)
        if posting is not None:
            out.append(posting)
    return out


def parse_job_detail(data: dict) -> JobDetail:
    d = data.get("jobDetails")
    if not isinstance(d, dict):
        return JobDetail(description="")
    raw = d.get("description")
    raw = raw if isinstance(raw, str) else ""
    external = d.get("applyRedirectUrl")
    return JobDetail(
        description=strip_html(raw),
        emails=extract_emails(raw),
        external_url=external if isinstance(external, str) and external else None,
    )

"""Indeed search results: the page embeds its job cards as JSON (window.mosaic.providerData
["mosaic-provider-jobcards"], observed live 2026-12-15); every posting is read from there."""
import json
import re
from datetime import datetime, timezone
from urllib.parse import urlencode

from jobapp.portals.base import JobPosting
from jobapp.portals.text import exp_from_text, parse_work_mode, strip_html

BASE = "https://in.indeed.com"
_CARDS = re.compile(r'window\.mosaic\.providerData\["mosaic-provider-jobcards"\]\s*=\s*(\{.*?\});\s*\n', re.S)


def search_url(keyword: str, location: str, days: int) -> str:
    """Newest first, posted within `days` days."""
    params = {"q": keyword}
    if location:
        params["l"] = location
    params |= {"fromage": str(days), "sort": "date"}
    return f"{BASE}/jobs?{urlencode(params)}"


def job_url(jobkey: str) -> str:
    return f"{BASE}/viewjob?jk={jobkey}"


def cards(html: str) -> list[dict]:
    """The page's job cards; [] when the page has none (a block page, an empty search)."""
    m = _CARDS.search(html)
    if not m:
        return []
    try:
        data = json.loads(m.group(1))
    except json.JSONDecodeError:
        return []
    return data.get("metaData", {}).get("mosaicProviderJobCardsModel", {}).get("results", []) or []


def parse_search(html: str) -> list[JobPosting]:
    out = []
    for c in cards(html):
        key, title, company = c.get("jobkey"), c.get("displayTitle") or c.get("title"), c.get("company")
        if not key or not title or not company or c.get("expired"):
            continue
        posted = c.get("pubDate") or c.get("createDate")
        snippet = strip_html(c.get("snippet") or "")
        location = c.get("formattedLocation") or ""
        exp_min, exp_max = exp_from_text(snippet)
        rating = c.get("companyRating") or None
        out.append(JobPosting(
            portal="indeed", portal_job_id=str(key), title=str(title).strip(), company=str(company).strip(),
            url=job_url(str(key)),
            posted_at=datetime.fromtimestamp(posted / 1000, tz=timezone.utc) if isinstance(posted, (int, float)) else None,
            location_text=location, work_mode="remote" if c.get("remoteLocation") else parse_work_mode(location),
            exp_min=exp_min, exp_max=exp_max, description=snippet,
            rating=float(rating) if rating else None, rating_count=c.get("companyReviewCount") or None,
        ))
    return out

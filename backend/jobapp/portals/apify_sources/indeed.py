"""Indeed jobs via the valig~indeed-jobs-scraper actor (owner's call 2026-12-15: Cloudflare blocks the app's own
browser on Indeed, so Apify's servers read the listings). All of its field names live in this file.

jobUrl is where the job is applied: the company's site (Workday, Greenhouse, any other), or an indeed.com page for
an "Apply with Indeed" job, which the owner applies to on Indeed (it is never queued)."""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from jobapp.apify import ApifyClient
from jobapp.matching import ProfileSpec
from jobapp.portals.base import JobPosting
from jobapp.portals.text import exp_from_text, parse_work_mode
from jobapp.timeutil import now_utc

from .base import ApifySource, items_only, job_type, parse_posted, search_keywords, search_locations, text_field, url_field

PORTAL = "indeed"
COUNTRY = "in"
# datePosted enum from the actor's input schema (build 1ed36eOTJBXIPCAHq): "", "1", "3", "7", "14" days.
DATE_POSTED = (1, 3, 7, 14)


def _date_posted(days: int) -> str:
    return str(next((d for d in DATE_POSTED if days <= d), DATE_POSTED[-1]))


def _is_indeed(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host == "indeed.com" or host.endswith(".indeed.com")


def _apply_url(url: str) -> str:
    """Indeed's own pages are served over https (the actor reports some as http)."""
    return "https://" + url.removeprefix("http://") if url.startswith("http://") and _is_indeed(url) else url


def _salary(item: dict) -> str:
    """"15-25 Lacs PA" for a yearly rupee range (the label the CTC filter reads), else a plain range; "" if none."""
    s = item.get("baseSalary") if isinstance(item.get("baseSalary"), dict) else {}
    lo, hi = s.get("min"), s.get("max") or s.get("min")
    if not isinstance(lo, (int, float)) or not isinstance(hi, (int, float)):
        return ""
    unit, cur = str(s.get("unitOfWork") or "").upper(), str(s.get("currencyCode") or "")
    if cur == "INR" and unit == "YEAR":
        return f"{lo / 100_000:g}-{hi / 100_000:g} Lacs PA"
    per = {"MONTH": " per month", "YEAR": " a year"}.get(unit, "")
    return f"{cur} {lo:g}-{hi:g}{per}".strip()


class IndeedJobsSource(ApifySource):
    def __init__(self, client: ApifyClient, session_factory: Callable[[], Session],
                 clock: Callable[[], datetime] = now_utc):
        super().__init__(PORTAL, client, session_factory, clock)
        # The location the last run searched: the actor leaves most cities blank, so it stands in.
        self._searched = ""

    def build_input(self, profile: ProfileSpec, turn: int) -> dict:
        """One keyword and one location per run, each rotating round-robin by turn."""
        inp: dict = {"country": COUNTRY}
        keywords = search_keywords(profile)
        if keywords:
            inp["title"] = keywords[turn % len(keywords)]
        locations = search_locations(profile)
        self._searched = locations[turn % len(locations)] if locations else ""
        if self._searched:
            inp["location"] = self._searched
        inp |= {"datePosted": _date_posted(profile.posted_within_days), "limit": self.spec.max_items}
        return inp

    def to_postings(self, items: list[dict]) -> list[JobPosting]:
        out: list[JobPosting] = []
        for item in items_only(items):
            employer = item.get("employer") if isinstance(item.get("employer"), dict) else {}
            key, title, company = text_field(item, "key"), text_field(item, "title"), text_field(employer, "name")
            if not (key and title and company) or item.get("expired") is True:
                continue
            place = item.get("location") if isinstance(item.get("location"), dict) else {}
            location = text_field(place, "city") or self._searched or "India"
            desc = item.get("description") if isinstance(item.get("description"), dict) else {}
            text = text_field(desc, "text")
            exp_min, exp_max = exp_from_text(text)
            types = item.get("jobTypes") if isinstance(item.get("jobTypes"), dict) else {}
            attrs = item.get("attributes") if isinstance(item.get("attributes"), dict) else {}
            rating = employer.get("ratingsValue")
            rated = isinstance(rating, (int, float)) and rating > 0  # an unrated employer reports 0 of 0
            job_url = f"https://in.indeed.com/viewjob?jk={key}"
            out.append(JobPosting(
                portal=PORTAL,
                portal_job_id=key,
                title=title,
                company=company,
                url=job_url,
                posted_at=parse_posted(item.get("datePublished")),
                location_text=location,
                work_mode=parse_work_mode(location),
                job_type=job_type(next((str(v) for v in types.values()), "")),
                exp_min=exp_min,
                exp_max=exp_max,
                salary_text=_salary(item),
                skills=tuple(str(v) for v in attrs.values() if isinstance(v, str))[:20],
                description=text,
                found_via=PORTAL,
                external_url=_apply_url(url_field(item, "jobUrl")) or job_url,
                rating=float(rating) if rated else None,
                rating_count=(employer.get("ratingsCount") or None) if rated else None,
                rating_url=url_field(employer, "companyPageUrl") or None,
            ))
        return out

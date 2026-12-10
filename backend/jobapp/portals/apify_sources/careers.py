"""Company careers sites via the pk07007~ats-jobs-api actor. All of its field names live in this file."""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from sqlalchemy.orm import Session

from jobapp.apify import ApifyClient
from jobapp.matching import ProfileSpec
from jobapp.portals.base import JobPosting
from jobapp.portals.text import strip_html
from jobapp.timeutil import now_utc

from .base import (
    ApifySource, items_only, job_type, parse_posted, search_keywords, search_locations, text_field, url_field,
)

PORTAL = "careers"
COUNTRIES = ["India"]
# The actor's workModes enum (remote, hybrid, onsite, unspecified, freelance) -> profile WorkMode.
WORK_MODES = {"remote": "remote", "hybrid": "hybrid", "onsite": "office"}


class CareersSource(ApifySource):
    def __init__(self, client: ApifyClient, session_factory: Callable[[], Session],
                 clock: Callable[[], datetime] = now_utc):
        super().__init__(PORTAL, client, session_factory, clock)

    def build_input(self, profile: ProfileSpec, turn: int) -> dict:
        """All keywords and all locations in one run (the actor ORs the keywords); turn is unused."""
        inp: dict = {
            "countries": list(COUNTRIES),
            "postedWithinDays": profile.posted_within_days,
            "includeDescription": True,
            "maxItems": self.spec.max_items,
        }
        keywords = search_keywords(profile)
        if keywords:
            inp["keywords"] = ",".join(keywords)
        cities = search_locations(profile)
        if cities:
            inp["city"] = cities
        return inp

    def to_postings(self, items: list[dict]) -> list[JobPosting]:
        out: list[JobPosting] = []
        for item in items_only(items):
            job_id, title, company = (text_field(item, k) for k in ("id", "title", "company"))
            apply_url = url_field(item, "applyUrl")
            if not (job_id and title and company and apply_url):
                continue
            mode = text_field(item, "workMode").lower()
            emp = text_field(item, "employmentType")
            out.append(JobPosting(
                portal=PORTAL,
                portal_job_id=job_id,
                title=title,
                company=company,
                # The careers page is the apply page.
                url=apply_url,
                posted_at=parse_posted(item.get("postedAt")),
                location_text=text_field(item, "location"),
                work_mode=WORK_MODES.get(mode),
                job_type=None if emp.lower() == "unspecified" else job_type(emp),
                salary_text=text_field(item, "salaryText"),
                description=strip_html(text_field(item, "description")),
                found_via=PORTAL,
                external_url=apply_url,
            ))
        return out

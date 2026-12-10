"""LinkedIn jobs via the johnvc~linkedin-jobs-api actor. All of its field names live in this file."""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from sqlalchemy.orm import Session

from jobapp.apify import ApifyClient
from jobapp.matching import ProfileSpec
from jobapp.portals.base import JobPosting
from jobapp.portals.text import parse_work_mode, strip_html
from jobapp.timeutil import now_utc

from .base import (
    ApifySource, items_only, job_type, parse_posted, search_keywords, search_locations, text_field, url_field,
)

PORTAL = "linkedin"
DEFAULT_LOCATION = "India"
# timeRange enum from the actor's published input schema (build IyUTnSSywmjvlx1zV):
# "past-day", "past-week", "past-month".
PAST_DAY = "past-day"
PAST_WEEK = "past-week"


class LinkedInJobsSource(ApifySource):
    def __init__(self, client: ApifyClient, session_factory: Callable[[], Session],
                 clock: Callable[[], datetime] = now_utc):
        super().__init__(PORTAL, client, session_factory, clock)

    def build_input(self, profile: ProfileSpec, turn: int) -> dict:
        """One keyword and one location per run, each rotating round-robin by turn."""
        inp: dict = {
            "timeRange": PAST_DAY if profile.posted_within_days <= 1 else PAST_WEEK,
            "maxJobs": self.spec.max_items,
        }
        keywords = search_keywords(profile)
        if keywords:
            inp["keyword"] = keywords[turn % len(keywords)]
        locations = search_locations(profile) or [DEFAULT_LOCATION]
        inp["location"] = locations[turn % len(locations)]
        return inp

    def to_postings(self, items: list[dict]) -> list[JobPosting]:
        out: list[JobPosting] = []
        for item in items_only(items):
            job_id, title, company = (text_field(item, k) for k in ("jobId", "title", "companyName"))
            job_url = url_field(item, "jobUrl")
            if not (job_id and title and company and job_url):
                continue
            location = text_field(item, "location")
            out.append(JobPosting(
                portal=PORTAL,
                portal_job_id=job_id,
                title=title,
                company=company,
                url=job_url,
                posted_at=parse_posted(item.get("postedDate")),
                location_text=location,
                work_mode=parse_work_mode(location),
                job_type=job_type(text_field(item, "employmentType")),
                salary_text=text_field(item, "salary"),
                description=strip_html(text_field(item, "description")),
                found_via=PORTAL,
                # An Easy Apply (LinkedIn) job has no applyUrl: the LinkedIn page is the link.
                external_url=url_field(item, "applyUrl") or job_url,
            ))
        return out

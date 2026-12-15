import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from jobapp import apify
from jobapp.apify import ACTORS
from jobapp.matching import ProfileSpec
from jobapp.models import ensure_defaults
from jobapp.portals.apify_sources import IndeedJobsSource
from jobapp.portals.base import external_kind

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "apify"
ITEMS = json.loads((FIXTURES / "indeed_jobs.json").read_text())["items"]


class FakeClient:
    def __init__(self, items=()):
        self.items, self.runs = list(items), []

    async def monthly_usage_usd(self) -> float:
        return 0.0

    async def run_actor(self, actor: str, input: dict) -> list[dict]:
        self.runs.append((actor, input))
        return self.items


@pytest.fixture
def source(engine, monkeypatch):
    monkeypatch.setattr(apify, "has_token", lambda: True)
    with Session(engine) as s:
        ensure_defaults(s)
        s.commit()
    client = FakeClient(ITEMS)
    src = IndeedJobsSource(client, lambda: Session(engine))
    src.client = client
    return src


def profile(**kw) -> ProfileSpec:
    values = dict(id=1, name="p", keywords=("data scientist", "ml engineer"), locations=("Pune", "Remote", "Bengaluru"))
    values.update(kw)
    return ProfileSpec(**values)


def test_the_indeed_actor_is_cheap_and_capped():
    spec = ACTORS["indeed"]
    assert spec.actor == "valig~indeed-jobs-scraper"
    assert spec.worst_case_usd <= 0.01


def test_each_run_searches_india_for_one_keyword_and_location_in_turn(source):
    first, second = source.build_input(profile(), 0), source.build_input(profile(), 1)
    assert first == {"country": "in", "title": "data scientist", "location": "Pune", "datePosted": "3",
                     "limit": ACTORS["indeed"].max_items}
    assert (second["title"], second["location"]) == ("ml engineer", "Bengaluru")
    assert source.build_input(profile(posted_within_days=1, locations=()), 0)["datePosted"] == "1"
    assert source.build_input(profile(posted_within_days=30), 0)["datePosted"] == "14"
    assert "location" not in source.build_input(profile(locations=()), 0)


async def test_jobs_become_postings_with_the_company_site_as_the_apply_link(source):
    jobs = await source.discover(profile())
    assert source.client.runs[0][0] == "valig~indeed-jobs-scraper"
    assert [j.portal_job_id for j in jobs] == ["f9a2025eb95f980d", "ca7da5019fb84c13", "4e4a4336f21c7876", "52fd06e849291450"]
    citi = jobs[0]
    assert (citi.portal, citi.title, citi.company, citi.found_via) == ("indeed", "Data Analytics Senior Analyst - C12 - PUNE", "Citi", "indeed")
    assert citi.url == "https://in.indeed.com/viewjob?jk=f9a2025eb95f980d"
    assert citi.external_url.startswith("https://jobs.citi.com/job/pune/")
    assert citi.posted_at == datetime(2026, 12, 14, 6, 0, tzinfo=timezone.utc)
    assert citi.location_text == "Pune"  # the actor leaves the city blank: the searched location stands in
    assert citi.job_type == "full_time" and citi.skills and citi.description.startswith("Job Overview")
    assert citi.salary_text == "15-25 Lacs PA"
    assert (citi.rating, citi.rating_count) == (3.9, 20525)
    assert jobs[2].rating is None  # an unrated employer (0 of 0)


async def test_company_site_jobs_route_to_the_robots_and_indeed_apply_jobs_stay_with_the_owner(source):
    jobs = {j.portal_job_id: j for j in await source.discover(profile())}
    assert external_kind(jobs["52fd06e849291450"].external_url) == "workday"
    indeed_apply = jobs["4e4a4336f21c7876"]
    assert indeed_apply.external_url == "https://in.indeed.com/job/oci-enterprise-agentic-ai-lead-4e4a4336f21c7876"
    assert external_kind(indeed_apply.external_url) == "other"

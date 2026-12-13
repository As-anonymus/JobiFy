import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from sqlalchemy.orm import Session

from jobapp import apify
from jobapp.apify import ACTORS, ApifyAuthError, ApifyClient, BudgetSkip
from jobapp.matching import ProfileSpec
from jobapp.models import ApifyUsage, ensure_defaults
from jobapp.portals.apify_sources import CareersSource, LinkedInJobsSource
from jobapp.portals.base import JobDetail, external_kind

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "apify"
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
WORKDAY_URL = "https://acme.wd5.myworkdayjobs.com/en-US/External/job/X_R1"


def load(name: str) -> list[dict]:
    data = json.loads((FIXTURES / name).read_text())
    assert next(iter(data)) == "_note"
    return data["items"]


class FakeClient:
    """Stands in for ApifyClient: records calls, never touches the network."""

    def __init__(self, items=(), usage=0.0):
        self.items = list(items)
        self.usage = usage
        self.runs: list[tuple[str, dict]] = []

    async def monthly_usage_usd(self) -> float:
        return self.usage

    async def run_actor(self, actor: str, input: dict) -> list[dict]:
        self.runs.append((actor, input))
        return self.items


@pytest.fixture
def session_factory(engine):
    with Session(engine) as s:
        ensure_defaults(s)
        s.commit()
    return lambda: Session(engine)


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setattr(apify, "has_token", lambda: True)


def profile(**kw) -> ProfileSpec:
    values = dict(id=1, name="p", keywords=("python", "spark"), locations=("Pune", "Bengaluru"))
    values.update(kw)
    return ProfileSpec(**values)


def linkedin(client=None, session_factory=None) -> LinkedInJobsSource:
    return LinkedInJobsSource(client or FakeClient(), session_factory or (lambda: None), clock=lambda: NOW)


def careers(client=None, session_factory=None) -> CareersSource:
    return CareersSource(client or FakeClient(), session_factory or (lambda: None), clock=lambda: NOW)


def test_linkedin_maps_items_to_postings():
    postings = {p.portal_job_id: p for p in linkedin().to_postings(load("linkedin_jobs.json"))}
    assert set(postings) == {"4000000001", "4000000002", "4000000003"}
    for p in postings.values():
        assert p.portal == "linkedin"
        assert p.found_via == "linkedin"
        assert p.external_url  # never None: external_kind is always set

    wd = postings["4000000001"]
    assert wd.title == "Senior Data Engineer"
    assert wd.company == "ACME Corp"
    assert wd.url == "https://www.linkedin.com/jobs/view/4000000001"
    assert wd.external_url == WORKDAY_URL
    assert external_kind(wd.external_url) == "workday"
    assert wd.posted_at == datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)
    assert wd.location_text == "Pune, Maharashtra, India"
    assert wd.description == "Build batch and streaming pipelines with Python and Spark."
    assert wd.job_type == "full_time"

    other = postings["4000000002"]
    assert other.external_url == "https://boards.greenhouse.io/globex/jobs/1234567"
    assert external_kind(other.external_url) == "greenhouse"
    assert other.posted_at == datetime(2026, 12, 9, tzinfo=timezone.utc)
    assert other.salary_text == "INR 20L - 30L"
    assert other.work_mode == "hybrid"
    assert other.job_type == "contract"

    li = postings["4000000003"]
    assert li.external_url == "https://www.linkedin.com/jobs/view/4000000003"
    assert li.posted_at == datetime(2026, 12, 7, 5, 30, tzinfo=timezone.utc)


def test_error_row_and_partial_items_are_skipped():
    src = linkedin()
    items = load("linkedin_jobs.json")
    error_row = [i for i in items if i.get("result_type") == "error"]
    no_title = [i for i in items if i.get("jobId") and not i.get("title")]
    assert error_row and no_title
    assert src.to_postings(error_row) == []
    assert src.to_postings(no_title) == []
    junk = [
        {"jobId": "1", "title": "T", "companyName": "C"},  # no jobUrl
        {"jobId": "2", "title": "T", "jobUrl": "https://www.linkedin.com/jobs/view/2"},  # no company
        {"title": "T", "companyName": "C", "jobUrl": "https://www.linkedin.com/jobs/view/3"},  # no id
        {"jobId": "4", "title": ["T"], "companyName": "C", "jobUrl": "https://x.example.com/4"},
        {"jobId": "5", "title": "T", "companyName": "C", "jobUrl": "https://x.example.com/5",
         "postedDate": "not a date", "applyUrl": 7},
        "not a dict",
        None,
    ]
    out = src.to_postings(junk)
    assert [p.portal_job_id for p in out] == ["5"]
    assert out[0].posted_at is None
    assert out[0].external_url == "https://x.example.com/5"
    assert careers().to_postings([{"result_type": "error"}, {"id": "x", "title": "T", "company": "C"}]) == []


def test_linkedin_input_rotates_keywords_and_locations():
    src = linkedin()
    p = profile(keywords=("a", "b"), locations=("X", "Y"))
    first = src.build_input(p, 0)
    second = src.build_input(p, 1)
    assert first["keyword"] == "a" and first["location"] == "X"
    assert second["keyword"] == "b" and second["location"] == "Y"
    assert src.build_input(p, 2)["keyword"] == "a"
    assert first["maxJobs"] == 50
    # Enum values from the actor's published OpenAPI input schema (past-day / past-week / past-month).
    assert src.build_input(profile(posted_within_days=3), 0)["timeRange"] == "past-week"
    assert src.build_input(profile(posted_within_days=1), 0)["timeRange"] == "past-day"


def test_careers_input():
    p = profile(keywords=("python", "data engineer"), locations=("Pune", "Bengaluru"), posted_within_days=5)
    inp = careers().build_input(p, 0)
    assert inp["countries"] == ["India"]
    assert inp["city"] == ["Pune", "Bengaluru"]
    assert inp["postedWithinDays"] == 5
    assert inp["includeDescription"] is True
    assert inp["maxItems"] == 40
    assert inp["keywords"] == "python,data engineer"


def test_careers_maps_items():
    postings = {p.portal_job_id: p for p in careers().to_postings(load("careers_jobs.json"))}
    assert set(postings) == {"wd-acme-R2", "gh-globex-555"}

    wd = postings["wd-acme-R2"]
    assert wd.portal == "careers" and wd.found_via == "careers"
    assert wd.title == "Data Engineer" and wd.company == "ACME Corp"
    assert wd.url == wd.external_url == "https://acme.wd5.myworkdayjobs.com/en-US/External/job/Pune/Data-Engineer_R2"
    assert external_kind(wd.external_url) == "workday"
    assert wd.posted_at == datetime(2026, 12, 9, tzinfo=timezone.utc)
    assert wd.work_mode == "hybrid"
    assert wd.job_type == "full_time"
    assert wd.description == "Build data pipelines in Python and Spark on AWS."

    gh = postings["gh-globex-555"]
    assert gh.external_url == "https://boards.greenhouse.io/globex/jobs/555"
    assert external_kind(gh.external_url) == "greenhouse"
    assert gh.work_mode == "office"
    assert gh.job_type == "contract"
    assert gh.salary_text == "INR 25,00,000 - 35,00,000"
    assert gh.location_text == "Bengaluru, Karnataka, India"


async def test_discover_records_usage_and_respects_budget(session_factory, token):
    items = load("linkedin_jobs.json")

    # Budget skip: the source's sub-budget is spent, so no run call is made.
    with session_factory() as s:
        s.add(ApifyUsage(month="2026-12", source="careers", items=2000, usd=2.0))
        s.commit()
    skipped = FakeClient(items=load("careers_jobs.json"))
    with pytest.raises(BudgetSkip, match="Monthly Apify budget reached"):
        await careers(skipped, session_factory).discover(profile())
    assert skipped.runs == []

    # Overall cap: Apify's own usage plus the worst case would exceed it.
    capped = FakeClient(items=items, usage=4.4999)
    with pytest.raises(BudgetSkip):
        await linkedin(capped, session_factory).discover(profile())
    assert capped.runs == []

    # A successful run records items=len(items) and returns the mapped postings.
    ok = FakeClient(items=items)
    src = linkedin(ok, session_factory)
    postings = await src.discover(profile(keywords=("a", "b"), locations=("X", "Y")))
    assert len(postings) == 3
    assert ok.runs[0][0] == ACTORS["linkedin"].actor
    assert ok.runs[0][1]["keyword"] == "a"
    with session_factory() as s:
        row = s.get(ApifyUsage, ("2026-12", "linkedin"))
        assert row.items == len(items)
        assert row.usd == pytest.approx(len(items) * ACTORS["linkedin"].usd_per_item)

    # The rotation advances per profile id, in memory.
    await src.discover(profile(keywords=("a", "b"), locations=("X", "Y")))
    await src.discover(profile(id=2, keywords=("a", "b"), locations=("X", "Y")))
    assert [r[1]["keyword"] for r in ok.runs] == ["a", "b", "a"]
    assert [r[1]["location"] for r in ok.runs] == ["X", "Y", "X"]


async def test_discover_without_token_makes_no_request(session_factory, monkeypatch):
    monkeypatch.setattr(apify, "has_token", lambda: False)

    def handler(request):
        raise AssertionError("no request expected")

    client = ApifyClient(httpx.AsyncClient(transport=httpx.MockTransport(handler)), lambda: "")
    with pytest.raises(ApifyAuthError):
        await linkedin(client, session_factory).discover(profile())


async def test_discover_skips_when_usage_unreadable(session_factory, token):
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(500)

    client = ApifyClient(httpx.AsyncClient(transport=httpx.MockTransport(handler)), lambda: "tok")
    with pytest.raises(BudgetSkip, match="Couldn't read Apify usage"):
        await careers(client, session_factory).discover(profile())
    assert calls == ["/v2/users/me/limits"]


async def test_fetch_details_no_network():
    def handler(request):
        raise AssertionError("no request expected")

    client = ApifyClient(httpx.AsyncClient(transport=httpx.MockTransport(handler)), lambda: "tok")
    li_src, cr_src = linkedin(client), careers(client)
    assert li_src.details_inline is True and cr_src.details_inline is True

    li = {p.portal_job_id: p for p in li_src.to_postings(load("linkedin_jobs.json"))}
    detail = await li_src.fetch_details(li["4000000001"])
    assert detail == JobDetail(description=li["4000000001"].description, external_url=WORKDAY_URL)
    detail = await li_src.fetch_details(li["4000000003"])
    assert detail.external_url == "https://www.linkedin.com/jobs/view/4000000003"

    gh = cr_src.to_postings(load("careers_jobs.json"))[1]
    detail = await cr_src.fetch_details(gh)
    assert detail.description == gh.description
    assert detail.external_url == "https://boards.greenhouse.io/globex/jobs/555"


async def test_fetch_details_stores_where_a_short_link_leads(monkeypatch):
    from dataclasses import replace as dc_replace

    from jobapp import links

    async def fake_resolve(url, http=None):
        return "https://jobs.acme.com/apply/1" if "lnkd.in" in url else None

    monkeypatch.setattr(links, "resolve", fake_resolve)
    client = ApifyClient(httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500))), lambda: "tok")
    li_src = linkedin(client)
    p = li_src.to_postings(load("linkedin_jobs.json"))[0]
    detail = await li_src.fetch_details(dc_replace(p, external_url="https://lnkd.in/abc"))
    assert detail.external_url == "https://jobs.acme.com/apply/1"
    detail = await li_src.fetch_details(dc_replace(p, external_url="https://jobs.other.com/x"))
    assert detail.external_url == "https://jobs.other.com/x"

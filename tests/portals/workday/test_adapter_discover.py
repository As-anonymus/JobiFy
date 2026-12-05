import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from jobapp.matching import ProfileSpec
from jobapp.models import WorkdayCompany
from jobapp.portals.base import PortalError, supports_apply
from jobapp.portals.workday.adapter import Captured, WorkdayAdapter

FIX = Path(__file__).parents[2] / "fixtures" / "workday"
NOW = datetime(2026, 12, 5, 6, 0, tzinfo=timezone.utc)
JOBS = json.loads((FIX / "jobs_search.json").read_text())["body"]
DETAIL = json.loads((FIX / "job_detail.json").read_text())["body"]


class FakePages:
    def __init__(self, by_host):
        self.by_host = by_host
        self.calls = []

    async def capture(self, url, *, path, method):
        self.calls.append((url, path, method))
        for host, cap in self.by_host.items():
            if host in url:
                return cap
        return Captured(200, None)


def add(session, name, host, site="Site", **kw):
    c = WorkdayCompany(name=name, careers_url=f"https://{host}/{site}", host=host,
                       tenant=host.split(".")[0], site=site, **kw)
    session.add(c)
    session.commit()
    return c.id


def make(engine, pages, sleeps):
    async def sleep(s):
        sleeps.append(s)
    return WorkdayAdapter(None, lambda: Session(engine), sleep=sleep, rng=random.Random(1),
                          now=lambda: NOW, pages=pages)


PROFILE = ProfileSpec(id=1, name="p", keywords=("data scientist",))
OK = Captured(200, JOBS)


async def test_no_companies_returns_empty(engine):
    pages = FakePages({})
    assert await make(engine, pages, []).discover(PROFILE) == []
    assert pages.calls == []


async def test_429_backs_off_one_company_only(engine):
    with Session(engine) as s:
        a = add(s, "A", "a.wd3.myworkdayjobs.com")
        add(s, "B", "b.wd3.myworkdayjobs.com")
    pages = FakePages({"a.wd3": Captured(429, None), "b.wd3": OK})
    sleeps = []
    ad = make(engine, pages, sleeps)
    postings = await ad.discover(PROFILE)
    assert postings and all(p.company == "B" for p in postings)
    with Session(engine) as s:
        ca = s.get(WorkdayCompany, a)
        assert ca.fail_streak == 1
        assert ca.next_scan_at == NOW + timedelta(minutes=30)
        assert "429" in ca.last_error
    assert len(sleeps) == 1 and 60 <= sleeps[0] <= 180
    n = len(pages.calls)
    await ad.discover(ProfileSpec(id=2, name="q", keywords=("other",)))
    assert all("a.wd3" not in c[0] for c in pages.calls[n:])


async def test_backoff_doubles_and_caps(engine):
    with Session(engine) as s:
        a = add(s, "A", "a.wd3.myworkdayjobs.com", fail_streak=9)
    ad = make(engine, FakePages({}), [])
    with pytest.raises(PortalError):
        await ad.discover(PROFILE)
    with Session(engine) as s:
        ca = s.get(WorkdayCompany, a)
        assert ca.fail_streak == 10 and ca.next_scan_at == NOW + timedelta(hours=6)


async def test_success_resets_failure_state(engine):
    with Session(engine) as s:
        a = add(s, "A", "a.wd3.myworkdayjobs.com", fail_streak=3, last_error="x",
                next_scan_at=NOW - timedelta(minutes=1))
    await make(engine, FakePages({"a.wd3": OK}), []).discover(PROFILE)
    with Session(engine) as s:
        ca = s.get(WorkdayCompany, a)
        assert (ca.fail_streak, ca.last_error, ca.last_scan_at) == (0, "", NOW)


async def test_all_companies_failing_raises_portal_error(engine):
    with Session(engine) as s:
        add(s, "A", "a.wd3.myworkdayjobs.com")
        add(s, "B", "b.wd3.myworkdayjobs.com")
    with pytest.raises(PortalError):
        await make(engine, FakePages({}), []).discover(PROFILE)


async def test_same_query_reused_within_cache_window(engine):
    with Session(engine) as s:
        add(s, "A", "a.wd3.myworkdayjobs.com")
    pages = FakePages({"a.wd3": OK})
    sleeps = []
    ad = make(engine, pages, sleeps)
    first = await ad.discover(PROFILE)
    second = await ad.discover(ProfileSpec(id=2, name="other", keywords=("Data Scientist",)))
    assert len(pages.calls) == 1 and first == second
    assert pages.calls[0][0].endswith("/Site?q=data%20scientist")
    assert pages.calls[0][1:] == ("/wday/cxs/a/Site/jobs", "POST")
    await ad.discover(ProfileSpec(id=3, name="third", keywords=("analyst",)))
    assert len(pages.calls) == 2 and len(sleeps) == 1


async def test_no_keywords_loads_without_query(engine):
    with Session(engine) as s:
        add(s, "A", "a.wd3.myworkdayjobs.com")
    pages = FakePages({"a.wd3": OK})
    await make(engine, pages, []).discover(ProfileSpec(id=1, name="p"))
    assert pages.calls[0][0] == "https://a.wd3.myworkdayjobs.com/Site"


async def test_disabled_companies_skipped(engine):
    with Session(engine) as s:
        add(s, "A", "a.wd3.myworkdayjobs.com", enabled=False)
    pages = FakePages({"a.wd3": OK})
    assert await make(engine, pages, []).discover(PROFILE) == []
    assert pages.calls == []


async def test_fetch_details(engine):
    pages = FakePages({"db.wd3": Captured(200, DETAIL)})
    ad = make(engine, pages, [])
    from jobapp.portals.base import JobPosting
    posting = JobPosting("workday", "db:R1", "T", "DB",
                         "https://db.wd3.myworkdayjobs.com/en-US/DBWebSite/job/x/y_R1", None)
    d = await ad.fetch_details(posting)
    assert d.complete and d.description
    assert pages.calls[0][1:] == ("/wday/cxs/db/DBWebSite/job/", "GET")
    assert not supports_apply(ad)

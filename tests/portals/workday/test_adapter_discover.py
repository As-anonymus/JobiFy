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


def make(engine, pages, sleeps, now=None):
    async def sleep(s):
        sleeps.append(s)
    return WorkdayAdapter(None, lambda: Session(engine), sleep=sleep, rng=random.Random(1),
                          now=now or (lambda: NOW), pages=pages)


class Clock:
    def __init__(self):
        self.t = NOW

    def __call__(self):
        return self.t

    def advance(self, **kw):
        self.t += timedelta(**kw)


class TickingPages(FakePages):
    def __init__(self, by_host, clock, step):
        super().__init__(by_host)
        self.clock, self.step = clock, step

    async def capture(self, url, *, path, method):
        self.clock.advance(**self.step)
        return await super().capture(url, path=path, method=method)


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
    assert supports_apply(ad)  # Task 7: apply exists


async def test_later_profile_failure_does_not_discard_earlier_success(engine):
    with Session(engine) as s:
        add(s, "B", "b.wd3.myworkdayjobs.com")

    class Flip(FakePages):
        async def capture(self, url, *, path, method):
            self.calls.append((url, path, method))
            return OK if len(self.calls) == 1 else Captured(429, None)

    ad = make(engine, Flip({}), [])
    first = await ad.discover(PROFILE)
    assert first
    assert await ad.discover(ProfileSpec(id=2, name="q", keywords=("other",))) == []


async def test_load_budget_stops_new_loads_and_next_scan_resumes(engine):
    with Session(engine) as s:
        for i in range(6):
            add(s, f"C{i}", f"c{i}.wd3.myworkdayjobs.com")
    clock = Clock()
    pages = TickingPages({f"c{i}.wd3": OK for i in range(6)}, clock, {"minutes": 4})
    ad = make(engine, pages, [], now=clock)
    await ad.discover(PROFILE)
    assert len(pages.calls) == 3
    with Session(engine) as s:
        untouched = [c for c in s.query(WorkdayCompany).all() if c.last_scan_at is None]
        assert len(untouched) == 3 and all(c.next_scan_at is None for c in untouched)
    seen = {c[0] for c in pages.calls}
    await ad.discover(ProfileSpec(id=2, name="q", keywords=("other",)))
    second = {c[0] for c in pages.calls[3:]}
    assert second.isdisjoint(seen) and len(second) == 3


async def test_detail_loads_are_paced_per_tenant(engine):
    with Session(engine) as s:
        add(s, "DB", "db.wd3.myworkdayjobs.com", site="DBWebSite")
    pages = FakePages({"db.wd3": Captured(200, DETAIL)})
    sleeps = []
    ad = make(engine, pages, sleeps)
    posting = _posting()
    await ad.fetch_details(posting)
    assert sleeps == []
    await ad.fetch_details(posting)
    assert len(sleeps) == 1 and 20 <= sleeps[0] <= 40


def _posting():
    from jobapp.portals.base import JobPosting
    return JobPosting("workday", "db:R1", "T", "DB",
                      "https://db.wd3.myworkdayjobs.com/en-US/DBWebSite/job/x/y_R1", None)


async def test_detail_429_backs_off_company(engine):
    with Session(engine) as s:
        cid = add(s, "DB", "db.wd3.myworkdayjobs.com", site="DBWebSite")
    ad = make(engine, FakePages({"db.wd3": Captured(429, None)}), [])
    with pytest.raises(PortalError):
        await ad.fetch_details(_posting())
    with Session(engine) as s:
        c = s.get(WorkdayCompany, cid)
        assert c.fail_streak == 1 and c.next_scan_at == NOW + timedelta(minutes=30) and "429" in c.last_error


async def test_detail_for_backed_off_company_does_not_load(engine):
    with Session(engine) as s:
        add(s, "DB", "db.wd3.myworkdayjobs.com", site="DBWebSite", fail_streak=1,
            next_scan_at=NOW + timedelta(minutes=10))
    pages = FakePages({"db.wd3": Captured(200, DETAIL)})
    with pytest.raises(PortalError):
        await make(engine, pages, []).fetch_details(_posting())
    assert pages.calls == []


async def test_cache_expires_after_ten_minutes(engine):
    with Session(engine) as s:
        add(s, "A", "a.wd3.myworkdayjobs.com")
    clock = Clock()
    pages = FakePages({"a.wd3": OK})
    ad = make(engine, pages, [], now=clock)
    await ad.discover(PROFILE)
    clock.advance(minutes=11)
    await ad.discover(PROFILE)
    assert len(pages.calls) == 2


async def test_backoff_doubling_step(engine):
    with Session(engine) as s:
        a = add(s, "A", "a.wd3.myworkdayjobs.com", fail_streak=1)
    with pytest.raises(PortalError):
        await make(engine, FakePages({}), []).discover(PROFILE)
    with Session(engine) as s:
        c = s.get(WorkdayCompany, a)
        assert c.fail_streak == 2 and c.next_scan_at == NOW + timedelta(minutes=60)


@pytest.mark.parametrize("body", [[], {"jobPostings": [1]}, {"jobPostings": "x"}])
async def test_parse_error_fails_only_that_company(engine, body):
    with Session(engine) as s:
        a = add(s, "A", "a.wd3.myworkdayjobs.com")
        add(s, "B", "b.wd3.myworkdayjobs.com")
    pages = FakePages({"a.wd3": Captured(200, body), "b.wd3": OK})
    postings = await make(engine, pages, []).discover(PROFILE)
    assert postings and all(p.company == "B" for p in postings)
    with Session(engine) as s:
        c = s.get(WorkdayCompany, a)
        assert c.fail_streak == 1 and c.last_error


async def test_sweep_closes_review_jobs_whose_workday_page_is_gone(engine, session, make_job):
    from jobapp.models import Application
    from jobapp.portals.closed import CLOSED_REASON

    gone_host, live_host = "gone.wd3.myworkdayjobs.com", "live.wd1.myworkdayjobs.com"
    pages = FakePages({gone_host: Captured(404, None), live_host: Captured(200, DETAIL)})
    ad = make(engine, pages, [])

    def app(status="matched", checked=None, **job):
        j = make_job(**job)
        j.link_checked_at = checked
        a = Application(job_id=j.id, status=status)
        session.add(a)
        session.flush()
        return a

    gone = app(portal="workday", portal_job_id="gone:R1", url=f"https://{gone_host}/en-US/Careers/job/Pune/Data_R1")
    live = app(portal="workday", portal_job_id="live:R2", url=f"https://{live_host}/en-US/Ext/job/Pune/DS_R2")
    handed = app(portal="naukri", external_kind="workday", external_url=f"https://{gone_host}/Careers/job/Pune/X_R3")
    fresh = app(portal="workday", portal_job_id="gone:R4", url=f"https://{gone_host}/en-US/Careers/job/P/R4",
                checked=NOW - timedelta(hours=2))
    applied = app(status="applied", portal="workday", portal_job_id="gone:R5", url=f"https://{gone_host}/en-US/Careers/job/P/R5")
    session.commit()

    assert await ad.sweep_closed(session, NOW) == 2
    session.expire_all()
    assert (gone.status, gone.last_error, handed.status) == ("skipped", CLOSED_REASON, "skipped")
    assert (live.status, fresh.status, applied.status) == ("matched", "matched", "applied")
    assert live.job.link_checked_at is not None
    assert [c[1] for c in pages.calls] == ["/wday/cxs/gone/Careers/job/", "/wday/cxs/live/Ext/job/",
                                         "/wday/cxs/gone/Careers/job/"]


async def test_sweep_checks_at_most_five_jobs(engine, session, make_job):
    from jobapp.models import Application

    pages = FakePages({})
    ad = make(engine, pages, [])
    for i in range(7):
        j = make_job(portal="workday", portal_job_id=f"t:R{i}", url=f"https://t.wd1.myworkdayjobs.com/en-US/S/job/P/R{i}")
        session.add(Application(job_id=j.id, status="matched"))
    session.commit()
    assert await ad.sweep_closed(session, NOW) == 0 and len(pages.calls) == 5


async def test_sweep_stops_when_workday_blocks(engine, session, make_job):
    from jobapp.models import Application

    pages = FakePages({"t.wd1": Captured(429, None)})
    ad = make(engine, pages, [])
    for i in range(3):
        j = make_job(portal="workday", portal_job_id=f"t:R{i}", url=f"https://t.wd1.myworkdayjobs.com/en-US/S/job/P/R{i}")
        session.add(Application(job_id=j.id, status="matched"))
    session.commit()
    assert await ad.sweep_closed(session, NOW) == 0 and len(pages.calls) == 1


async def test_sweep_stamps_unreadable_urls_so_they_never_hog_the_slots(engine, session, make_job):
    from jobapp.models import Application

    pages = FakePages({})
    ad = make(engine, pages, [])
    bad = make_job(portal="naukri", external_kind="workday", external_url="https://x.wd1.myworkdayjobs.com/")
    session.add(Application(job_id=bad.id, status="matched"))
    session.commit()
    await ad.sweep_closed(session, NOW)
    session.expire_all()
    assert bad.link_checked_at is not None and pages.calls == []


async def test_sweep_spaces_page_loads_like_discovery(engine, session, make_job):
    from jobapp.models import Application

    sleeps = []
    ad = make(engine, FakePages({}), sleeps)
    for i, host in enumerate(("a.wd1.myworkdayjobs.com", "b.wd1.myworkdayjobs.com")):
        j = make_job(portal="workday", portal_job_id=f"x:R{i}", url=f"https://{host}/en-US/S/job/P/R{i}")
        session.add(Application(job_id=j.id, status="matched"))
    session.commit()
    await ad.sweep_closed(session, NOW)
    assert len(sleeps) == 1 and sleeps[0] >= 60  # the global gap before the second company's page


async def test_sweep_leaves_a_job_the_owner_moved_while_it_was_loading(engine, session, make_job):
    from jobapp.models import Application

    j = make_job(portal="workday", portal_job_id="g:R1", url="https://g.wd1.myworkdayjobs.com/en-US/S/job/P/R1")
    a = Application(job_id=j.id, status="matched")
    session.add(a)
    session.commit()

    class OwnerActs(FakePages):
        async def capture(self, url, *, path, method):
            with Session(engine) as other:
                other.get(Application, a.id).status = "applied"
                other.commit()
            return Captured(404, None)

    assert await make(engine, OwnerActs({}), []).sweep_closed(session, NOW) == 0
    session.expire_all()
    assert a.status == "applied"


async def test_a_lost_connection_puts_no_company_on_hold(engine, is_online):
    from jobapp.portals.base import PortalOffline

    with Session(engine) as s:
        a = add(s, "A", "a.wd3.myworkdayjobs.com")
    is_online.value = False
    with pytest.raises(PortalOffline):
        await make(engine, FakePages({}), []).discover(PROFILE)
    with Session(engine) as s:
        ca = s.get(WorkdayCompany, a)
        assert (ca.fail_streak, ca.next_scan_at, ca.last_error) == (0, None, "")

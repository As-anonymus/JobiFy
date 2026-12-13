"""The daily LinkedIn Apply-link check over local fixture pages in a throwaway headless Chrome (every
request aborted, dead proxy): no network, never linkedin.com."""
import random
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from playwright.async_api import async_playwright
from sqlalchemy import select
from sqlalchemy.orm import Session

from jobapp import apply_queue
from jobapp.apply_queue import ApplyQueue
from jobapp.locks import PortalLocks
from jobapp.models import (AppSettings, Application, ApplicationEvent, Job, PortalSettings, PortalState, Profile,
                           ScanLog, WorkdayCompany)
from jobapp.portals.base import ApplyResult
from jobapp.portals.linkedin import linkcheck
from jobapp.portals.linkedin.linkcheck import LinkChecker

pytestmark = pytest.mark.browser

NOW = datetime(2026, 12, 4, 6, 0, tzinfo=timezone.utc)  # 11:30 IST, inside LinkedIn's hours
NIGHT = datetime(2026, 12, 3, 21, 30, tzinfo=timezone.utc)
WD = "https://acme.wd3.myworkdayjobs.com/en-US/Careers/job/Pune/DS_JR1"
EASY_HTML = '<body><button aria-label="Easy Apply to this job">Easy Apply</button></body>'
WD_HTML = (f'<body><a aria-label="Apply on company website" '
           f'href="/safety/go/?url=https%3A%2F%2Facme.wd3.myworkdayjobs.com%2Fen-US%2FCareers%2Fjob%2FPune%2FDS_JR1">'
           f'Apply</a></body>')
OTHER_HTML = '<body><a aria-label="Apply on company website" href="https://careers.example.com/j/1">Apply</a></body>'
CHALLENGE_HTML = '<body><div role="dialog">Quick security check: verify you are human</div></body>'


class Fixture:
    """A browser whose "linkedin" pages load the HTML registered for the opened URL."""

    def __init__(self, real_page):
        self.real, self.pages, self.opened = real_page, {}, []

    async def context(self, portal):
        assert portal == "linkedin"
        return SimpleNamespace(new_page=self._new_page)

    async def _new_page(self):
        return self

    # page API used by linkcheck
    url = "about:blank"

    async def goto(self, url, **kw):
        self.opened.append(url)
        html, final = self.pages.get(url, (EASY_HTML, url))
        await self.real.set_content(html)
        self.url = final

    def locator(self, sel):
        return self.real.locator(sel)

    async def evaluate(self, *a, **kw):
        return await self.real.evaluate(*a, **kw)

    async def close(self):
        pass


@pytest.fixture
async def fx():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            channel="chrome", headless=True, proxy={"server": "http://127.0.0.1:9"},
            ignore_default_args=["--disable-extensions", "--disable-component-extensions-with-background-pages"])
        ctx = await browser.new_context()
        await ctx.route("**/*", lambda route: route.abort())
        try:
            yield Fixture(await ctx.new_page())
        finally:
            await ctx.close()
            await browser.close()


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(linkcheck, "PAGE_MS", 300)
    monkeypatch.setattr(linkcheck, "now_utc", lambda: NOW)


@pytest.fixture
def make(session, fx, make_application):
    def job_app(url, status="matched", **kw):
        app = make_application(status=status, **kw)
        app.job.portal, app.job.external_url, app.job.url = "linkedin", "https://www.linkedin.com/jobs/view/" + url, \
            "https://www.linkedin.com/jobs/view/" + url
        app.job.external_kind = "other"
        session.commit()
        return app

    return job_app


def checker(session, fx, waits=None, on_handoff=None):
    waits = [] if waits is None else waits

    async def sleep(s):
        waits.append(s)

    return LinkChecker(lambda: Session(session.get_bind()), fx, PortalLocks(), random.Random(1),
                       on_handoff=on_handoff, sleep=sleep)


def link(n):
    return "https://www.linkedin.com/jobs/view/" + n


def logs(session):
    session.expire_all()
    return session.scalars(select(ScanLog).where(ScanLog.portal == "linkedin_links")).all()


async def test_linkcheck_workday_link_adds_company_and_routes_job(session, fx, make):
    app = make("1")
    profile = Profile(name="p", auto_apply=False, portal_auto_apply={"workday": True})
    session.add(profile)
    session.flush()
    app.profile_id = profile.id
    session.commit()
    fx.pages[link("1")] = (WD_HTML, link("1"))
    kicked = []
    stats = await checker(session, fx, on_handoff=lambda kind: kicked.append(kind)).run_once()
    assert stats == {"checked": 1, "workday": 1, "easy": 0, "other": 0}
    session.expire_all()
    job = session.get(Job, app.job_id)
    assert (job.external_url, job.external_kind) == (WD, "workday") and job.link_checked_at is not None
    [company] = session.scalars(select(WorkdayCompany)).all()
    assert company.source == "linkedin" and company.host == "acme.wd3.myworkdayjobs.com"
    assert session.get(Application, app.id).status == "queued" and kicked == ["workday"]
    assert ApplyQueue.queued_count(session, "workday") == 1 and ApplyQueue.queued_count(session, "linkedin") == 0
    [row] = logs(session)
    assert row.stats == stats


async def test_linkcheck_workday_link_without_auto_apply_stays_in_review(session, fx, make):
    app = make("1")
    fx.pages[link("1")] = (WD_HTML, link("1"))
    await checker(session, fx).run_once()
    session.expire_all()
    assert session.get(Application, app.id).status == "matched"
    assert session.get(Job, app.job_id).external_kind == "workday" and len(session.scalars(select(WorkdayCompany)).all()) == 1


async def test_linkcheck_auto_queued_job_routed_to_workday_without_auto_apply_returns_to_review(session, fx, make):
    auto = make("1", status="queued")
    auto.events.append(ApplicationEvent(kind="queued", source="auto", at=auto.updated_at))
    mine = make("2", status="queued")
    mine.events.append(ApplicationEvent(kind="queued", source="owner", at=mine.updated_at))
    session.commit()
    for n in ("1", "2"):
        fx.pages[link(n)] = (WD_HTML, link(n))
    await checker(session, fx).run_once()
    session.expire_all()
    assert session.get(Application, auto.id).status == "matched"  # Workday auto-apply is off
    assert session.get(Application, mine.id).status == "queued"  # the owner asked for this one


async def test_linkcheck_easy_apply_job_unchanged_but_marked_checked(session, fx, make):
    app = make("1", status="queued")
    stats = await checker(session, fx).run_once()
    assert stats == {"checked": 1, "workday": 0, "easy": 1, "other": 0}
    session.expire_all()
    job = session.get(Job, app.job_id)
    assert job.external_kind == "other" and job.external_url == link("1") and job.link_checked_at is not None
    assert session.get(Application, app.id).status == "queued"
    assert await checker(session, fx).run_once() is None  # checked jobs are never opened again


async def test_linkcheck_other_link_becomes_company_site(session, fx, make):
    app = make("1", status="queued")
    fx.pages[link("1")] = (OTHER_HTML, link("1"))
    stats = await checker(session, fx).run_once()
    assert stats == {"checked": 1, "workday": 0, "easy": 0, "other": 1}
    session.expire_all()
    job = session.get(Job, app.job_id)
    assert (job.external_url, job.external_kind) == ("https://careers.example.com/j/1", "other")
    assert session.get(Application, app.id).status == "matched"
    assert ApplyQueue.queued_count(session, "linkedin") == 0 and not session.scalars(select(WorkdayCompany)).all()


async def test_linkcheck_closed_job_is_skipped(session, fx, make):
    from jobapp.portals.closed import CLOSED_REASON

    app = make("1", status="queued")
    fx.pages[link("1")] = ("<body><main><h1>Data Scientist</h1><span>No longer accepting applications</span></main></body>", link("1"))
    stats = await checker(session, fx).run_once()
    assert stats["closed"] == 1 and stats["checked"] == 1
    session.expire_all()
    app = session.get(Application, app.id)
    assert app.status == "skipped" and app.last_error == CLOSED_REASON


async def test_linkcheck_daily_cap_and_hours(session, fx, make, monkeypatch):
    apps = [make(str(n)) for n in range(1, 5)]
    for n, a in enumerate(apps):  # job 4 is the newest
        a.job.first_seen_at = NOW - timedelta(days=4 - n)
    session.get(PortalSettings, "linkedin").linkcheck_daily_cap = 2
    session.commit()
    waits = []
    stats = await checker(session, fx, waits).run_once()
    assert stats["checked"] == 2 and fx.opened == [link("4"), link("3")]  # newest first, cap 2
    assert len(waits) == 1 and 30 <= waits[0] <= 90
    assert await checker(session, fx).run_once() is None and len(fx.opened) == 2  # today's cap is spent
    session.get(PortalSettings, "linkedin").linkcheck_daily_cap = 20
    session.commit()
    monkeypatch.setattr(linkcheck, "now_utc", lambda: NIGHT)  # 03:00 IST: outside active hours
    assert await checker(session, fx).run_once() is None and len(fx.opened) == 2
    monkeypatch.setattr(linkcheck, "now_utc", lambda: NOW + timedelta(days=1))  # a new local day
    assert (await checker(session, fx).run_once())["checked"] == 2


async def test_linkcheck_challenge_sets_needs_login_and_stops(session, fx, make):
    make("1")
    make("2")
    for n in ("1", "2"):
        fx.pages[link(n)] = (CHALLENGE_HTML, link(n))
    stats = await checker(session, fx).run_once()
    assert len(fx.opened) == 1 and stats["checked"] == 0 and stats["stopped"] == "needs_login"
    session.expire_all()
    state = session.get(PortalState, "linkedin")
    assert state.health == "needs_login"
    assert all(j.link_checked_at is None for j in session.scalars(select(Job)))
    assert await checker(session, fx).run_once() is None and len(fx.opened) == 1  # stays stopped
    assert logs(session)[0].stats["stopped"] == "needs_login"


async def test_linkcheck_checkpoint_url_stops(session, fx, make):
    make("1")
    fx.pages[link("1")] = (EASY_HTML, "https://www.linkedin.com/checkpoint/challenge/x")
    assert (await checker(session, fx).run_once())["stopped"] == "needs_login"


@pytest.mark.parametrize("setup", ["app_paused", "portal_paused", "needs_login", "error"])
async def test_linkcheck_skips_when_paused_or_needs_login(session, fx, make, setup):
    make("1")
    state = session.get(PortalState, "linkedin")
    if setup == "app_paused":
        session.get(AppSettings, 1).paused = True
    elif setup == "portal_paused":
        state.paused = True
    else:
        state.health = setup
    session.commit()
    assert await checker(session, fx).run_once() is None and fx.opened == []


async def test_linkcheck_only_picks_unchecked_linkedin_jobs_needing_a_check(session, fx, make, make_application):
    make("1", status="applied")
    make("2", status="failed")
    wd = make("3")
    wd.job.external_kind, wd.job.external_url = "workday", WD
    naukri = make_application(status="matched")
    naukri.job.external_url, naukri.job.external_kind = link("9"), "other"
    off = make("4")
    off.job.external_url = "https://careers.example.com/x"
    session.commit()
    assert await checker(session, fx).run_once() is None and fx.opened == []


async def test_easy_apply_workday_handoff_upserts_company(session, make_application, tmp_path, monkeypatch):
    monkeypatch.setattr(apply_queue, "now_utc", lambda: NOW)
    app = make_application(status="queued")
    app.job.portal, app.job.external_url, app.job.external_kind = "linkedin", link("1"), "other"
    session.commit()
    from helpers import FakeApplyAdapter
    adapter = FakeApplyAdapter(results=[ApplyResult("failed", reason="Not Easy Apply", external_url=WD)],
                               name="linkedin")
    q = ApplyQueue(lambda: Session(session.get_bind()), {"linkedin": adapter}, PortalLocks(), random.Random(1),
                   screenshots_dir=tmp_path / "shots")
    q._schedule = lambda portal, run_at: None
    await q._run("linkedin")
    session.expire_all()
    [company] = session.scalars(select(WorkdayCompany)).all()
    assert company.source == "linkedin" and company.host == "acme.wd3.myworkdayjobs.com"
    assert session.get(Application, app.id).status == "queued"
    assert session.get(Job, app.job_id).external_kind == "workday"

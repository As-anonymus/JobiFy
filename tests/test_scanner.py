import random
from datetime import timedelta

from helpers import NOW, FakeAdapter, no_sleep, posting
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from jobapp import scanner
from jobapp.models import AppSettings, Application, PortalState
from jobapp.portals.base import PortalError, PortalNeedsLogin
from jobapp.scanner import ScanScheduler, run_scan


async def test_run_scan_stores_matches(session, profile_row):
    stats = await run_scan(session, FakeAdapter(postings=[posting("N1")]), NOW, no_sleep)
    assert stats["new"] == 1 and session.get(PortalState, "naukri").health == "ok"
    state = session.get(PortalState, "naukri")
    assert state.last_scan_at == NOW and state.last_stats["new"] == 1
    assert session.scalar(select(func.count()).select_from(Application)) == 1


async def test_no_profiles_does_nothing(session):
    adapter = FakeAdapter(postings=[posting("N1")])
    assert await run_scan(session, adapter, NOW, no_sleep) == {"seen": 0, "duplicate": 0, "filtered": 0, "new": 0}
    assert adapter.calls == 0


async def test_needs_login_pauses_portal(session, profile_row):
    await run_scan(session, FakeAdapter(raises=PortalNeedsLogin()), NOW, no_sleep)
    state = session.get(PortalState, "naukri")
    assert state.health == "needs_login" and "login expired" in state.last_error
    again = FakeAdapter(postings=[posting("N1")])
    assert await run_scan(session, again, NOW, no_sleep) == {"skipped": "needs_login"} and again.calls == 0


async def test_portal_error_recorded_and_next_scan_runs(session, profile_row):
    await run_scan(session, FakeAdapter(raises=PortalError("boom")), NOW, no_sleep)
    state = session.get(PortalState, "naukri")
    assert state.health == "error" and state.last_error == "boom"
    stats = await run_scan(session, FakeAdapter(postings=[posting("N1")]), NOW, no_sleep)
    assert stats["new"] == 1 and state.health == "ok" and state.last_error == ""


async def test_unexpected_error_does_not_propagate(session, profile_row):
    await run_scan(session, FakeAdapter(raises=ValueError("odd")), NOW, no_sleep)
    state = session.get(PortalState, "naukri")
    assert state.health == "error" and state.last_error == "odd"


async def test_fetch_details_error_keeps_stored_matches(session, profile_row):
    class Flaky(FakeAdapter):
        async def fetch_details(self, p):
            if p.portal_job_id == "N2":
                raise PortalNeedsLogin()
            return await super().fetch_details(p)

    await run_scan(session, Flaky(postings=[posting("N1"), posting("N2", title="Senior Data Scientist")]), NOW, no_sleep)
    assert session.scalar(select(func.count()).select_from(Application)) == 1
    assert session.get(PortalState, "naukri").health == "needs_login"


async def test_paused_skips(session, profile_row):
    session.get(AppSettings, 1).paused = True
    session.commit()
    assert await run_scan(session, FakeAdapter(postings=[]), NOW, no_sleep) == {"skipped": "paused"}


async def test_scheduler_schedules_and_reschedules(engine, monkeypatch):
    async def noop(*a, **k):
        return {}

    monkeypatch.setattr(scanner, "run_scan", noop)
    monkeypatch.setattr(scanner, "now_utc", lambda: NOW)  # 11:30 IST, active
    sched = ScanScheduler(lambda: Session(engine), {"naukri": FakeAdapter()}, random.Random(1))
    sched.start()
    try:
        assert sched._scheduler.get_job("naukri") is not None
        await sched._run("naukri")
        with Session(engine) as s:
            nxt = s.get(PortalState, "naukri").next_scan_at
        assert NOW + timedelta(minutes=15) <= nxt <= NOW + timedelta(minutes=25)
        assert sched._scheduler.get_job("naukri") is not None
    finally:
        sched.shutdown()

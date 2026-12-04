import asyncio
import random
from datetime import datetime, timedelta, timezone

from helpers import NOW, FakeAdapter, no_sleep, posting
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from jobapp import scanner
from jobapp.models import AppSettings, Application, PortalSettings, PortalState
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


def _sched(engine, monkeypatch, now=NOW, calls=None, adapter=None):
    async def fake_run_scan(*a, **k):
        if calls is not None:
            calls.append(1)
        return {}

    monkeypatch.setattr(scanner, "run_scan", fake_run_scan)
    monkeypatch.setattr(scanner, "now_utc", lambda: now)
    return ScanScheduler(lambda: Session(engine), {"naukri": adapter or FakeAdapter()}, random.Random(1))


def _next_at(engine):
    with Session(engine) as s:
        return s.get(PortalState, "naukri").next_scan_at


async def test_past_due_job_still_fires(engine, monkeypatch):
    sched = ScanScheduler(lambda: Session(engine), {"naukri": FakeAdapter()}, random.Random(1))
    fired = []

    async def fake_run(portal):
        fired.append(portal)

    monkeypatch.setattr(sched, "_run", fake_run)
    sched._scheduler.start()
    try:
        sched._schedule("naukri", datetime.now(timezone.utc) - timedelta(hours=1))
        await asyncio.sleep(0.3)
        assert fired == ["naukri"]
    finally:
        sched.shutdown()


async def test_store_error_recorded_and_earlier_match_kept(session, profile_row, monkeypatch):
    real = scanner.store_match

    def boom(session, c, detail, now):
        if c.posting.portal_job_id == "N2":
            raise IntegrityError("stmt", {}, Exception("dup"))
        return real(session, c, detail, now)

    monkeypatch.setattr(scanner, "store_match", boom)
    await run_scan(session, FakeAdapter(postings=[posting("N1"), posting("N2", title="Senior Data Scientist")]),
                   NOW, no_sleep)
    state = session.get(PortalState, "naukri")
    assert state.health == "error"
    assert session.scalar(select(func.count()).select_from(Application)) == 1


async def test_candidate_outside_hours_moves_to_next_morning(engine, monkeypatch):
    now = datetime(2026, 12, 4, 15, 25, tzinfo=timezone.utc)  # 20:55 IST
    sched = _sched(engine, monkeypatch, now=now)
    with Session(engine) as s:
        ps = s.get(PortalSettings, "naukri")
        ps.scan_min_minutes = ps.scan_max_minutes = 15  # candidate 21:10 IST
        s.commit()
    await sched._run("naukri")
    nxt = _next_at(engine)
    assert datetime(2026, 12, 5, 3, 30, tzinfo=timezone.utc) <= nxt <= datetime(2026, 12, 5, 3, 35, tzinfo=timezone.utc)


async def test_run_while_inactive_skips_scan_and_reschedules(engine, monkeypatch):
    calls = []
    now = datetime(2026, 12, 3, 21, 30, tzinfo=timezone.utc)  # 03:00 IST
    sched = _sched(engine, monkeypatch, now=now, calls=calls)
    await sched._run("naukri")
    assert calls == []
    nxt = _next_at(engine)  # 09:00-09:05 IST same day = 03:30-03:35 UTC
    assert datetime(2026, 12, 4, 3, 30, tzinfo=timezone.utc) <= nxt <= datetime(2026, 12, 4, 3, 35, tzinfo=timezone.utc)


async def test_scan_now_and_running_flag(engine, monkeypatch):
    calls = []
    sched = _sched(engine, monkeypatch, calls=calls)
    sched._scheduler.start()
    try:
        assert sched.scan_now("naukri") is True
        sched._running.add("naukri")
        assert sched.scan_now("naukri") is False
        await sched._run("naukri")  # overlapping run is a no-op
        assert calls == []
        sched._running.discard("naukri")
        await sched._run("naukri")
        assert calls == [1]
        assert "naukri" not in sched._running
    finally:
        sched.shutdown()


async def test_crash_in_run_scan_still_reschedules(engine, monkeypatch):
    sched = _sched(engine, monkeypatch)

    async def crash(*a, **k):
        raise RuntimeError("kaboom")

    monkeypatch.setattr(scanner, "run_scan", crash)
    await sched._run("naukri")
    nxt = _next_at(engine)
    assert NOW + timedelta(minutes=15) <= nxt <= NOW + timedelta(minutes=25)
    assert "naukri" not in sched._running


async def test_session_factory_failure_still_schedules_next_job(engine, monkeypatch):
    sched = _sched(engine, monkeypatch)
    sched._session_factory = lambda: (_ for _ in ()).throw(RuntimeError("db locked"))
    added = []
    monkeypatch.setattr(sched, "_schedule", lambda portal, at: added.append((portal, at)))
    await sched._run("naukri")
    assert len(added) == 1 and added[0][0] == "naukri"
    assert NOW + timedelta(minutes=15) <= added[0][1] <= NOW + timedelta(minutes=25)

import asyncio
import random
from datetime import datetime, timedelta, timezone

import pytest
from helpers import DETAIL, NOW, FakeAdapter, RecordingBrowser, no_sleep, posting, spec
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from jobapp import scanner
from jobapp.ingest import select_new_matches
from jobapp.models import AppSettings, Application, Job, PortalSettings, PortalState
from jobapp.portals.base import PortalError, PortalNeedsLogin
from jobapp.scanner import ScanScheduler, run_scan


async def test_run_scan_stores_matches(session, profile_row):
    stats = await run_scan(session, FakeAdapter(postings=[posting("N1")]), NOW, no_sleep, no_sleep)
    assert stats["new"] == 1 and session.get(PortalState, "naukri").health == "ok"
    state = session.get(PortalState, "naukri")
    assert state.last_scan_at == NOW and state.last_stats["new"] == 1
    assert session.scalar(select(func.count()).select_from(Application)) == 1


async def test_no_profiles_does_nothing(session):
    adapter = FakeAdapter(postings=[posting("N1")])
    assert await run_scan(session, adapter, NOW, no_sleep, no_sleep) == {"seen": 0, "duplicate": 0, "filtered": 0, "new": 0}
    assert adapter.calls == 0


async def test_needs_login_pauses_portal(session, profile_row):
    await run_scan(session, FakeAdapter(raises=PortalNeedsLogin()), NOW, no_sleep, no_sleep)
    state = session.get(PortalState, "naukri")
    assert state.health == "needs_login" and "login expired" in state.last_error
    again = FakeAdapter(postings=[posting("N1")])
    assert await run_scan(session, again, NOW, no_sleep, no_sleep) == {"skipped": "needs_login"} and again.calls == 0


async def test_portal_error_recorded_and_next_scan_runs(session, profile_row):
    await run_scan(session, FakeAdapter(raises=PortalError("boom")), NOW, no_sleep, no_sleep)
    state = session.get(PortalState, "naukri")
    assert state.health == "error" and state.last_error == "boom"
    stats = await run_scan(session, FakeAdapter(postings=[posting("N1")]), NOW, no_sleep, no_sleep)
    assert stats["new"] == 1 and state.health == "ok" and state.last_error == ""


async def test_unexpected_error_does_not_propagate(session, profile_row):
    await run_scan(session, FakeAdapter(raises=ValueError("odd")), NOW, no_sleep, no_sleep)
    state = session.get(PortalState, "naukri")
    assert state.health == "error" and state.last_error == "odd"


async def test_fetch_details_error_keeps_stored_matches(session, profile_row):
    class Flaky(FakeAdapter):
        async def fetch_details(self, p):
            if p.portal_job_id == "N2":
                raise PortalNeedsLogin()
            return await super().fetch_details(p)

    await run_scan(session, Flaky(postings=[posting("N1"), posting("N2", title="Senior Data Scientist")]), NOW, no_sleep, no_sleep)
    assert session.scalar(select(func.count()).select_from(Application)) == 1
    assert session.get(PortalState, "naukri").health == "needs_login"


async def test_detail_fetch_failure_is_left_for_review(session, profile_row):
    from helpers import FakeApplyAdapter

    class Broken(FakeApplyAdapter):  # can apply, so auto-apply is live
        async def fetch_details(self, p):
            if p.portal_job_id == "N2":
                raise RuntimeError("detail page timed out")
            return await super().fetch_details(p)

    profile_row.auto_apply = True
    session.commit()
    adapter = Broken()
    adapter.postings = [posting("N1"), posting("N2", title="Senior Data Scientist")]
    await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    status = {a.job.portal_job_id: a.status for a in session.scalars(select(Application))}
    assert status == {"N1": "queued", "N2": "matched"}


async def test_paused_skips(session, profile_row):
    session.get(AppSettings, 1).paused = True
    session.commit()
    assert await run_scan(session, FakeAdapter(postings=[]), NOW, no_sleep, no_sleep) == {"skipped": "paused"}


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

    def boom(session, c, detail, now, **kw):
        if c.posting.portal_job_id == "N2":
            raise IntegrityError("stmt", {}, Exception("dup"))
        return real(session, c, detail, now, **kw)

    monkeypatch.setattr(scanner, "store_match", boom)
    await run_scan(session, FakeAdapter(postings=[posting("N1"), posting("N2", title="Senior Data Scientist")]),
                   NOW, no_sleep, no_sleep)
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
        assert sched.scan_now("naukri") == "started"
        sched._running.add("naukri")
        assert sched.scan_now("naukri") == "running"
        await sched._run("naukri")  # overlapping run is a no-op
        assert calls == []
        sched._running.discard("naukri")
        await sched._run("naukri")
        assert calls == [1]
        assert "naukri" not in sched._running and not sched.is_scanning("naukri")
    finally:
        sched.shutdown()


async def test_scan_now_reasons(engine, monkeypatch):
    sched = _sched(engine, monkeypatch)
    sched._scheduler.start()
    try:
        assert sched.scan_now("naukri") == "started"
        with Session(engine) as s:
            s.get(AppSettings, 1).paused = True
            s.commit()
        assert sched.scan_now("naukri") == "paused"
        with Session(engine) as s:
            s.get(AppSettings, 1).paused = False
            s.get(PortalState, "naukri").health = "needs_login"
            s.commit()
        assert sched.scan_now("naukri") == "needs_login"
        with Session(engine) as s:
            s.get(PortalState, "naukri").health = "ok"
            s.commit()
        monkeypatch.setattr(scanner, "now_utc", lambda: datetime(2026, 12, 3, 21, 30, tzinfo=timezone.utc))
        assert sched.scan_now("naukri") == "inactive"  # 03:00 IST
        sched._running.add("naukri")
        assert sched.scan_now("naukri") == "running"
    finally:
        sched.shutdown()


async def test_scan_waits_for_portal_lock_and_kicks_apply_queue(engine, monkeypatch):
    from jobapp.locks import PortalLocks

    calls, kicked = [], []
    monkeypatch.setattr(scanner, "now_utc", lambda: NOW)

    async def fake_run_scan(*a, **k):
        calls.append(sched.is_scanning("naukri"))
        return {}

    monkeypatch.setattr(scanner, "run_scan", fake_run_scan)
    locks = PortalLocks()
    sched = ScanScheduler(lambda: Session(engine), {"naukri": FakeAdapter()}, random.Random(1),
                          locks=locks, after_scan=kicked.append)
    async with locks.get("naukri"):  # e.g. an apply is using the portal's browser
        task = asyncio.create_task(sched._run("naukri"))
        await asyncio.sleep(0.05)
        assert calls == [] and not sched.is_scanning("naukri")  # waiting is not scanning
        assert sched.scan_now("naukri") == "running"
    await task
    assert calls == [True] and kicked == ["naukri"] and not sched.is_scanning("naukri")


async def test_stop_cancels_in_flight_scan(engine, monkeypatch):
    with Session(engine) as s:
        _add_profiles(s, 1)
    monkeypatch.setattr(scanner, "now_utc", lambda: NOW)
    sched = ScanScheduler(lambda: Session(engine), {"naukri": HangingAdapter()}, random.Random(1))
    sched._scheduler.start()
    task = asyncio.create_task(sched._run("naukri"))
    await asyncio.sleep(0.05)
    assert sched.is_scanning("naukri")
    await asyncio.wait_for(sched.stop(), timeout=5)
    assert task.done() and not sched._scheduler.running
    assert not sched.is_scanning("naukri") and "naukri" not in sched._running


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


@pytest.mark.parametrize("error", [PortalError("navigation failed"), TypeError("bad detail json"), KeyError("x")])
async def test_bad_detail_page_falls_back_to_posting_description(session, profile_row, error):
    class BadDetail(FakeAdapter):
        async def fetch_details(self, p):
            if p.portal_job_id == "N1":
                raise error
            return await super().fetch_details(p)

    postings = [posting("N1", description="Mail hr@acme.in"), posting("N2", title="Senior Data Scientist")]
    stats = await run_scan(session, BadDetail(postings=postings), NOW, no_sleep, no_sleep)
    assert stats["new"] == 2 and session.get(PortalState, "naukri").health == "ok"
    job = session.scalar(select(Job).where(Job.portal_job_id == "N1"))
    assert job.description == "Mail hr@acme.in" and job.emails == ["hr@acme.in"]


def _add_profiles(session, n):
    from jobapp.models import Profile

    for i in range(n):
        session.add(Profile(name=f"P{i}", keywords=["Data Scientist"], locations=["Pune"], work_modes=["hybrid"]))
    session.commit()


async def test_detail_fetches_capped_per_scan(session, profile_row):
    fetched = []

    class Counting(FakeAdapter):
        async def fetch_details(self, p):
            fetched.append(p.portal_job_id)
            return await super().fetch_details(p)

    postings = [posting(f"N{i}", company=f"Company {i}") for i in range(15)]
    stats = await run_scan(session, Counting(postings=postings), NOW, no_sleep, no_sleep)
    assert scanner.MAX_DETAILS_PER_SCAN == 12
    assert fetched == [f"N{i}" for i in range(12)]
    assert stats["new"] == 12 and stats["deferred"] == 3
    assert session.scalar(select(func.count()).select_from(Application)) == 12
    # the deferred ones were not stored, so the next scan finds and stores them
    stats = await run_scan(session, Counting(postings=postings), NOW, no_sleep, no_sleep)
    assert stats["new"] == 3 and stats["deferred"] == 0
    assert session.scalar(select(func.count()).select_from(Application)) == 15


async def test_gap_between_profile_searches_only(session):
    _add_profiles(session, 3)
    events = []

    class Recording(FakeAdapter):
        async def discover(self, profile):
            events.append("search")
            return []

    async def gap():
        events.append("gap")

    await run_scan(session, Recording(), NOW, no_sleep, gap)
    assert events == ["search", "gap", "search", "gap", "search"]


async def test_scheduler_delays_use_rng_ranges(engine, monkeypatch):
    slept = []

    async def fake_sleep(s):
        slept.append(s)

    monkeypatch.setattr(scanner.asyncio, "sleep", fake_sleep)
    sched = ScanScheduler(lambda: Session(engine), {"naukri": FakeAdapter()}, random.Random(3))
    for _ in range(20):
        await sched._profile_delay()
    assert all(20 <= s <= 60 for s in slept) and len(set(slept)) > 1


class HangingAdapter(FakeAdapter):
    async def discover(self, profile):
        await asyncio.Event().wait()


async def test_hung_scan_times_out_marks_error_drops_browser_and_reschedules(engine, monkeypatch):
    with Session(engine) as s:
        _add_profiles(s, 1)
    monkeypatch.setattr(scanner, "now_utc", lambda: NOW)
    browser = RecordingBrowser()
    sched = ScanScheduler(lambda: Session(engine), {"naukri": HangingAdapter()}, random.Random(1),
                          browser=browser, scan_timeout=0.05)
    await asyncio.wait_for(sched._run("naukri"), timeout=5)
    with Session(engine) as s:
        state = s.get(PortalState, "naukri")
        assert state.health == "error" and "timed out" in state.last_error
        assert NOW + timedelta(minutes=15) <= state.next_scan_at <= NOW + timedelta(minutes=25)
    assert browser.dropped == ["naukri"]
    assert "naukri" not in sched._running and sched.scan_now("naukri") == "started"


def test_default_scan_timeout_is_25_minutes(engine):
    assert ScanScheduler(lambda: Session(engine), {})._scan_timeout == 25 * 60


def test_app_gives_scheduler_the_browser(settings_factory, engine, monkeypatch):
    from fastapi.testclient import TestClient

    import jobapp.main as main_mod
    from jobapp.browser import BrowserManager

    made = []

    class FakeScheduler:
        def __init__(self, session_factory, adapters, **kw):
            made.append(kw)

        def start(self):
            pass

        async def stop(self):
            pass

    queues = []

    class FakeQueue(FakeScheduler):
        def __init__(self, session_factory, adapters, locks, **kw):
            queues.append({"locks": locks, **kw})

        def kick(self, portal):
            pass

    settings = settings_factory(scheduler_enabled=True)
    monkeypatch.setattr(main_mod, "ScanScheduler", FakeScheduler)
    monkeypatch.setattr(main_mod, "ApplyQueue", FakeQueue)
    with TestClient(main_mod.create_app(settings, engine=engine)) as c:
        queue = c.app.state.apply_queue
        assert isinstance(queue, FakeQueue)
    assert isinstance(made[0]["browser"], BrowserManager)
    assert made[0]["after_scan"] == queue.kick
    assert made[0]["locks"] is queues[0]["locks"]
    assert queues[0]["browser"] is made[0]["browser"]
    assert queues[0]["screenshots_dir"] == settings.data_dir / "screenshots"


def test_lifespan_stops_workers_before_closing_browser(settings_factory, engine, monkeypatch):
    from fastapi.testclient import TestClient

    import jobapp.main as main_mod
    from jobapp.browser import BrowserManager

    order = []

    class Worker:
        def __init__(self, *a, **kw):
            pass

        def start(self):
            pass

        def kick(self, portal):
            pass

    class BrokenScheduler(Worker):
        async def stop(self):
            order.append("scheduler")
            raise RuntimeError("stop failed")

    class Queue(Worker):
        async def stop(self):
            order.append("queue")

    async def close(self):
        order.append("browser")

    monkeypatch.setattr(main_mod, "ScanScheduler", BrokenScheduler)
    monkeypatch.setattr(main_mod, "ApplyQueue", Queue)
    monkeypatch.setattr(BrowserManager, "close", close)
    with TestClient(main_mod.create_app(settings_factory(scheduler_enabled=True), engine=engine)):
        pass
    assert order == ["scheduler", "queue", "browser"]


async def test_hung_browser_drop_does_not_block_rescheduling(engine, monkeypatch):
    with Session(engine) as s:
        _add_profiles(s, 1)
    monkeypatch.setattr(scanner, "now_utc", lambda: NOW)
    monkeypatch.setattr(scanner, "DROP_TIMEOUT_SECONDS", 0.05, raising=False)

    class StuckBrowser:
        async def drop(self, portal):
            await asyncio.Event().wait()

    sched = ScanScheduler(lambda: Session(engine), {"naukri": HangingAdapter()}, random.Random(1),
                          browser=StuckBrowser(), scan_timeout=0.05)
    await asyncio.wait_for(sched._run("naukri"), timeout=5)
    assert _next_at(engine) is not None and "naukri" not in sched._running


async def test_auto_apply_profile_queues_only_for_applying_adapter(session, profile_row):
    profile_row.auto_apply = True
    session.commit()

    class Applying(FakeAdapter):
        async def apply(self, job, bank): ...

    await run_scan(session, Applying(postings=[posting("N1")]), NOW, no_sleep, no_sleep)
    assert session.scalar(select(Application.status)) == "queued"
    session.query(Application).delete()
    session.query(Job).delete()
    session.commit()
    await run_scan(session, FakeAdapter(postings=[posting("N1")]), NOW, no_sleep, no_sleep)
    assert session.scalar(select(Application.status)) == "matched"


async def test_run_after_stop_does_nothing(engine, monkeypatch):
    sched = _sched(engine, monkeypatch)
    called = []

    async def scan(*a, **k):
        called.append(1)
        return {}

    monkeypatch.setattr(scanner, "run_scan", scan)
    await sched.stop()
    await sched._run("naukri")
    assert called == [] and "naukri" not in sched._running



WD_REDIRECT = "https://acme.wd3.myworkdayjobs.com/en-US/Careers/job/Pune/Data-Scientist_JR123?x=1"


class DetailAdapter(FakeAdapter):
    def __init__(self, *a, external_url=None, on_fetch=None, **k):
        super().__init__(*a, **k)
        self.external_url, self.on_fetch, self.fetched = external_url, on_fetch, []

    async def fetch_details(self, posting):
        from jobapp.portals.base import JobDetail
        self.fetched.append(posting.portal_job_id)
        if self.on_fetch:
            self.on_fetch()
        await asyncio.sleep(0)
        return JobDetail(description="x", external_url=self.external_url)


def _wd_posting():
    return posting("acme:JR123", portal="workday", company="Acme Health", title="Sr Data Scientist",
                   url="https://acme.wd3.myworkdayjobs.com/Careers/job/Pune/Data-Scientist_JR123")


async def test_workday_posting_rechecked_right_before_store(engine, session, profile_row):
    """A Naukri scan stores the redirect while the Workday scan awaits detail fetches."""
    from jobapp.ingest import select_new_matches, store_match
    from jobapp.portals.base import JobDetail

    def naukri_stores_redirect():
        with Session(engine) as other:
            c = select_new_matches(other, [posting("N1", company="Zed")], [profile_row.to_spec()], NOW)[0][0]
            store_match(other, c, JobDetail(description="x", external_url=WD_REDIRECT), NOW)

    adapter = DetailAdapter(postings=[_wd_posting()], name="workday", on_fetch=naukri_stores_redirect)
    stats = await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    assert session.scalar(select(func.count()).select_from(Application)) == 1
    assert stats["duplicate"] == 1 and stats["new"] == 0


async def test_dropped_naukri_duplicate_is_remembered_and_not_refetched(session, profile_row):
    from jobapp.ingest import select_new_matches, store_match
    from jobapp.models import SeenPosting
    from jobapp.portals.base import JobDetail

    c = select_new_matches(session, [_wd_posting()], [profile_row.to_spec()], NOW)[0][0]
    store_match(session, c, JobDetail(description="x"), NOW)
    adapter = DetailAdapter(postings=[posting("N1", company="Zed")], external_url=WD_REDIRECT)
    first = await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    assert first["duplicate"] == 1 and first["new"] == 0 and adapter.fetched == ["N1"]
    [seen] = session.scalars(select(SeenPosting)).all()
    assert (seen.portal, seen.portal_job_id) == ("naukri", "N1") and seen.reason
    second = await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    assert adapter.fetched == ["N1"] and second["duplicate"] == 1 and second["new"] == 0
    assert session.scalar(select(func.count()).select_from(Application)) == 1


async def test_handoff_auto_queue_needs_workday_adapter_and_profile_setting(session, profile_row):
    profile_row.portal_auto_apply = {"workday": True}
    session.commit()

    def run(**kw):
        url = WD_REDIRECT.replace("JR123", "JR" + kw["pid"])
        adapter = DetailAdapter(postings=[posting(kw.pop("pid"), company=kw["pid2"])], external_url=url)
        return run_scan(session, adapter, NOW, no_sleep, no_sleep, handoff_can_apply=kw["can"])

    await run(pid="N1", pid2="A", can=True)
    await run(pid="N2", pid2="B", can=False)
    statuses = dict(session.execute(select(Job.portal_job_id, Application.status).join(Application)).all())
    assert statuses == {"N1": "queued", "N2": "matched"}


async def test_scan_also_kicks_workday_queue(engine, monkeypatch):
    monkeypatch.setattr(scanner, "now_utc", lambda: NOW)

    async def fake_run_scan(*a, **k):
        assert k["handoff_can_apply"]["workday"] is True
        return {}

    monkeypatch.setattr(scanner, "run_scan", fake_run_scan)
    kicked = []

    class WorkdayApplier(FakeAdapter):
        async def apply(self, job, bank):
            pass

    def after(portal):
        kicked.append(portal)
        if portal == "naukri":
            raise RuntimeError("boom")

    sched = ScanScheduler(lambda: Session(engine),
                          {"naukri": FakeAdapter(), "workday": WorkdayApplier(name="workday")},
                          random.Random(1), after_scan=after)
    await sched._run("naukri")
    assert kicked == ["naukri", "workday"]  # a failing first kick does not skip the second


from jobapp.portals.base import InviteInfo
from jobapp.models import SeenPosting


def _inv(id, kind="direct", **kw):
    return posting(id, invite=InviteInfo(kind, "nvite", None, "hello", None), **kw)


class InviteAdapter(FakeAdapter):
    def __init__(self, invites=(), invites_raises=None, **kw):
        super().__init__(**kw)
        self.invites = list(invites)
        self.invites_raises = invites_raises
        self.fetched = []

    async def discover_invites(self):
        if self.invites_raises is not None:
            raise self.invites_raises
        return list(self.invites)

    async def fetch_details(self, p):
        self.fetched.append(p.portal_job_id)
        return await super().fetch_details(p)


async def test_invite_for_stored_job_marks_existing(session, profile_row):
    await run_scan(session, FakeAdapter(postings=[posting("N1")]), NOW, no_sleep, no_sleep)
    stats = await run_scan(session, InviteAdapter(invites=[_inv("N1", "form")]), NOW, no_sleep, no_sleep)
    assert stats["invites_marked"] == 1
    app = session.scalars(select(Application)).one()
    assert app.job.invite_kind == "form" and [e.kind for e in app.events] == ["matched", "invited"]
    assert session.scalar(select(func.count()).select_from(SeenPosting)) == 1  # remembered past the dedupe window


async def test_invite_found_duplicate_after_details_is_marked_not_remembered(session, profile_row, monkeypatch):
    # stored by another portal's scan between discovery and the detail check
    from jobapp import ingest

    adapter = InviteAdapter(invites=[_inv("I1")])
    first = await run_scan(session, FakeAdapter(postings=[posting("N0", company="Zed")]), NOW, no_sleep, no_sleep)
    assert first["new"] == 1
    orig = adapter.fetch_details

    async def storing(p):
        await orig(p)
        ingest.store_match(session, ingest.Candidate(posting("X1", title=p.title, company=p.company), 1,
                                                     ingest.MatchResult(100, ())), DETAIL, NOW)
        return DETAIL

    adapter.fetch_details = storing
    stats = await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    assert stats["duplicate"] == 1 and stats["invites_marked"] == 1 and stats["new"] == 0
    assert session.scalar(select(func.count()).select_from(SeenPosting)) == 0


async def test_form_and_mail_invites_never_queued(session, profile_row):
    from helpers import FakeApplyAdapter

    class Both(FakeApplyAdapter):
        async def discover_invites(self):
            return [_inv("I1", "form", company="A"), _inv("I2", "mail", company="B"), _inv("I3", company="C")]

    profile_row.auto_apply = True
    session.commit()
    await run_scan(session, Both(), NOW, no_sleep, no_sleep)
    status = {a.job.portal_job_id: a.status for a in session.scalars(select(Application))}
    assert status == {"I1": "matched", "I2": "matched", "I3": "queued"}


async def test_invites_failure_keeps_search_results(session, profile_row):
    adapter = InviteAdapter(postings=[posting("N1")], invites_raises=RuntimeError("endpoint moved"))
    stats = await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    assert stats["invites_error"] == "endpoint moved" and stats["new"] == 1
    assert session.get(PortalState, "naukri").health == "ok"
    assert session.scalar(select(func.count()).select_from(Application)) == 1


async def test_invites_login_wall_sets_needs_login(session, profile_row):
    adapter = InviteAdapter(postings=[posting("N1")], invites_raises=PortalNeedsLogin())
    assert await run_scan(session, adapter, NOW, no_sleep, no_sleep) == {"error": "needs_login"}
    assert session.get(PortalState, "naukri").health == "needs_login"


async def test_invites_first_within_detail_cap(session, profile_row):
    postings = [posting(f"N{i}", company=f"Company {i}") for i in range(15)]
    invites = [_inv(f"I{i}", company=f"Invite Co {i}") for i in range(2)]
    adapter = InviteAdapter(postings=postings, invites=invites)
    stats = await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    assert adapter.fetched[:2] == ["I0", "I1"] and len(adapter.fetched) == 12
    assert stats["deferred"] == 5


async def test_invite_delay_before_discover_invites(session, profile_row):
    order = []

    async def delay():
        order.append("delay")

    class A(InviteAdapter):
        async def discover_invites(self):
            order.append("invites")
            return []

    await run_scan(session, A(postings=[posting("N1")]), NOW, no_sleep, delay)
    assert order == ["delay", "invites"]


async def test_invite_duplicate_by_workday_url_marked_once_and_fetched_once(session, profile_row):
    from jobapp.ingest import Candidate, store_match
    from jobapp.matching import MatchResult

    wd = _wd_posting()
    store_match(session, Candidate(wd, profile_row.id, MatchResult(100, ())), DETAIL, NOW)
    inv = _inv("I1", company="Other Co", title="Other Role")
    adapter = type("A", (DetailAdapter,), {"discover_invites": lambda self: _async([inv])})(
        external_url=wd.url)
    s1 = await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    assert s1["invites_marked"] == 1 and s1["new"] == 0
    wd_app = session.scalars(select(Application).join(Job).where(Job.portal == "workday")).one()
    assert wd_app.job.invite_kind == "direct" and [e.kind for e in wd_app.events].count("invited") == 1
    s2 = await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    assert adapter.fetched.count("I1") == 1 and "invites_marked" not in s2
    assert [e.kind for e in wd_app.events].count("invited") == 1


async def test_invite_duplicate_with_nothing_markable_is_remembered(session, profile_row):
    from jobapp.ingest import Candidate, store_match
    from jobapp.matching import MatchResult

    wd = _wd_posting()
    app = store_match(session, Candidate(wd, profile_row.id, MatchResult(100, ())), DETAIL, NOW)
    app.status = "applied"
    session.commit()
    inv = _inv("I1", company="Other Co", title="Other Role")
    adapter = type("A", (DetailAdapter,), {"discover_invites": lambda self: _async([inv])})(external_url=wd.url)
    await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    assert adapter.fetched.count("I1") == 1
    assert session.scalar(select(func.count()).select_from(SeenPosting)) == 1


async def _async(v):
    return v


# --- Naukri recommended jobs ---

class RecoAdapter(FakeAdapter):
    def __init__(self, reco=(), reco_raises=None, **kw):
        super().__init__(**kw)
        self.reco = list(reco)
        self.reco_raises = reco_raises
        self.reco_calls = 0

    async def discover_recommended(self):
        self.reco_calls += 1
        if self.reco_raises is not None:
            raise self.reco_raises
        return list(self.reco)


def _reco(id, found_via="reco_profile", **kw):
    return posting(id, found_via=found_via, **kw)


async def test_reco_read_when_due_and_sets_next_2h(session, profile_row):
    adapter = RecoAdapter(postings=[posting("N1")], reco=[_reco("R1", company="Reco Co")])
    stats = await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    state = session.get(PortalState, "naukri")
    assert adapter.reco_calls == 1 and stats["new"] == 2
    assert scanner.RECO_INTERVAL == timedelta(hours=2)
    assert state.reco_next_at == NOW + timedelta(hours=2)
    found = {j.portal_job_id: j.found_via for j in session.scalars(select(Job))}
    assert found == {"N1": "search", "R1": "reco_profile"}
    await run_scan(session, adapter, NOW + timedelta(minutes=30), no_sleep, no_sleep)
    assert adapter.reco_calls == 1
    await run_scan(session, adapter, NOW + timedelta(hours=2), no_sleep, no_sleep)
    assert adapter.reco_calls == 2


async def test_reco_delay_before_read(session, profile_row):
    order = []

    async def delay():
        order.append("delay")

    class A(RecoAdapter):
        async def discover_recommended(self):
            order.append("reco")
            return []

    await run_scan(session, A(postings=[posting("N1")]), NOW, no_sleep, delay)
    assert order == ["delay", "reco"]


async def test_reco_failure_keeps_search_results(session, profile_row):
    adapter = RecoAdapter(postings=[posting("N1", title="Search job", description="Data Scientist, GenAI")],
                          reco_raises=PortalError("timeout"))
    stats = await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    state = session.get(PortalState, "naukri")
    assert stats["reco_error"] == "timeout" and state.health == "ok" and state.last_error == ""
    assert {j.title for j in session.scalars(select(Job))} == {"Search job"}
    assert state.reco_next_at == NOW + timedelta(hours=2)  # a failed read waits too: no hammering


async def test_reco_unexpected_error_keeps_search_results(session, profile_row):
    adapter = RecoAdapter(postings=[posting("N1")], reco_raises=RuntimeError("odd"))
    stats = await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    assert stats["reco_error"] == "odd" and stats["new"] == 1
    assert session.get(PortalState, "naukri").health == "ok"


async def test_reco_login_wall_sets_needs_login(session, profile_row):
    adapter = RecoAdapter(postings=[posting("N1")], reco_raises=PortalNeedsLogin())
    assert await run_scan(session, adapter, NOW, no_sleep, no_sleep) == {"error": "needs_login"}
    state = session.get(PortalState, "naukri")
    assert state.health == "needs_login" and state.reco_next_at is None


async def test_search_wins_over_reco_for_same_job(session, profile_row):
    adapter = RecoAdapter(postings=[posting("N1")], reco=[_reco("N1", found_via="reco_handpicked")])
    stats = await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    job = session.scalars(select(Job)).one()
    assert job.found_via == "search" and stats["new"] == 1 and stats["duplicate"] == 1


async def test_deferred_reco_matches_reread_next_scan(session, profile_row):
    reco = [_reco(f"R{i}", company=f"Reco Co {i}") for i in range(15)]
    adapter = RecoAdapter(reco=reco)
    stats = await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    assert stats["deferred"] == 3 and session.get(PortalState, "naukri").reco_next_at is None  # due on the next scan
    stats = await run_scan(session, adapter, NOW + timedelta(minutes=20), no_sleep, no_sleep)
    assert adapter.reco_calls == 2 and stats["new"] == 3 and stats["deferred"] == 0
    assert session.get(PortalState, "naukri").reco_next_at == NOW + timedelta(minutes=20, hours=2)
    assert session.scalar(select(func.count()).select_from(Application)) == 15


async def test_reco_stats_counted(session, profile_row):
    reco = [_reco(f"R{i}", company=f"Reco Co {i}") for i in range(5)]
    stats = await run_scan(session, RecoAdapter(reco=reco), NOW, no_sleep, no_sleep)
    assert stats["reco_seen"] == 5 and "reco_error" not in stats
    stats = await run_scan(session, RecoAdapter(reco=reco), NOW + timedelta(minutes=20), no_sleep, no_sleep)
    assert "reco_seen" not in stats  # not due: not read


async def test_adapter_without_reco_is_unaffected(session, profile_row):
    stats = await run_scan(session, FakeAdapter(postings=[posting("N1")]), NOW, no_sleep, no_sleep)
    assert "reco_seen" not in stats and session.get(PortalState, "naukri").reco_next_at is None


async def test_search_leftovers_alone_do_not_reread_reco(session, profile_row):
    postings = [posting(f"N{i}", company=f"Company {i}") for i in range(15)]
    reco = [_reco("R1", company="Reco Co", location_text="Chennai", work_mode="onsite")]  # filtered out
    stats = await run_scan(session, RecoAdapter(postings=postings, reco=reco), NOW, no_sleep, no_sleep)
    assert stats["deferred"] == 3 and stats["reco_seen"] == 1
    assert session.get(PortalState, "naukri").reco_next_at == NOW + timedelta(hours=2)


# --- Apify sources -------------------------------------------------------------------------------

import httpx  # noqa: E402

from jobapp import apify  # noqa: E402
from jobapp.apify import ACTORS, ApifyAuthError, ApifyClient, ApifyCreditError, BudgetSkip  # noqa: E402
from jobapp.models import ApifyUsage  # noqa: E402
from jobapp.portals.apify_sources import LinkedInJobsSource  # noqa: E402
from jobapp.portals.base import InviteInfo  # noqa: E402


class _InlineAdapter(FakeAdapter):
    details_inline = True

    def __init__(self, postings=(), raises=None, name="linkedin"):
        super().__init__(postings, raises, name=name)

    async def fetch_details(self, p):
        from jobapp.portals.base import JobDetail

        return JobDetail(description="x", external_url=p.external_url)


def _no_http(request):
    raise AssertionError(f"unexpected request {request.url}")


async def test_source_without_token_needs_token_no_http(session, profile_row, monkeypatch):
    monkeypatch.setattr(apify, "has_token", lambda: False)
    http = httpx.AsyncClient(transport=httpx.MockTransport(_no_http))
    src = LinkedInJobsSource(ApifyClient(http, lambda: "tok"), lambda: Session(session.get_bind()))
    stats = await run_scan(session, src, NOW, no_sleep, no_sleep)
    state = session.get(PortalState, "linkedin")
    assert state.health == "needs_token" and state.last_error == "Apify token missing or invalid"
    assert stats == {"error": "needs_token"}
    await http.aclose()


async def test_inline_source_stores_all_matches(session, profile_row):
    posts = [posting(f"L{i}", portal="linkedin", company=f"Co{i}", url=f"https://www.linkedin.com/jobs/view/{i}",
                     external_url=f"https://boards.greenhouse.io/x/jobs/{i + 1}") for i in range(30)]

    async def boom():
        raise AssertionError("delay awaited")

    stats = await run_scan(session, _InlineAdapter(posts), NOW, boom, boom)
    assert stats["new"] == 30 and stats["deferred"] == 0
    assert session.scalar(select(func.count()).select_from(Application)) == 30


async def test_budget_skip_recorded_not_error(session, profile_row):
    session.get(PortalState, "linkedin").health = "error"
    session.get(PortalState, "linkedin").last_error = "old"
    session.commit()
    stats = await run_scan(session, _InlineAdapter(raises=BudgetSkip("Monthly Apify budget reached")),
                           NOW, no_sleep, no_sleep)
    state = session.get(PortalState, "linkedin")
    assert stats == {"skipped": "Monthly Apify budget reached"} == state.last_stats
    assert state.health == "error" and state.last_error == "old"  # unchanged


async def test_budget_skip_keeps_earlier_profiles_postings(session, profile_row):
    from jobapp.models import Profile

    session.add(Profile(name="second", keywords=["python"], locations=["Pune"], work_modes=["hybrid"]))
    session.commit()

    class Second(_InlineAdapter):
        async def discover(self, profile):
            self.calls += 1
            if self.calls == 2:
                raise BudgetSkip("Monthly Apify budget reached")
            return list(self.postings)

    stats = await run_scan(session, Second([posting("L1", portal="linkedin",
                                                    external_url="https://x.example.com/1")]),
                           NOW, no_sleep, no_sleep)
    assert stats["new"] == 1 and stats["skipped"] == "Monthly Apify budget reached"


async def test_credit_error_pauses_until_next_month(session, profile_row):
    now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    stats = await run_scan(session, _InlineAdapter(raises=ApifyCreditError("Apify credit exhausted")),
                           now, no_sleep, no_sleep)
    state = session.get(PortalState, "linkedin")
    assert state.health == "error"
    assert state.last_error == "Apify credit used up — sources paused until next month"
    assert state.next_scan_at == datetime(2027, 1, 1, tzinfo=timezone.utc)
    assert "error" in stats
    # December -> January rolls the year; a non-December month does not
    await run_scan(session, _InlineAdapter(raises=ApifyCreditError("x")),
                   datetime(2026, 3, 31, 23, 0, tzinfo=timezone.utc), no_sleep, no_sleep)
    assert session.get(PortalState, "linkedin").next_scan_at == datetime(2026, 4, 1, tzinfo=timezone.utc)


async def test_auth_error_from_actor_is_needs_token(session, profile_row):
    await run_scan(session, _InlineAdapter(raises=ApifyAuthError("Apify authorization failed")),
                   NOW, no_sleep, no_sleep)
    state = session.get(PortalState, "linkedin")
    assert state.health == "needs_token" and state.last_error == "Apify token missing or invalid"


async def test_transport_error_is_ordinary_portal_error(session, profile_row):
    await run_scan(session, _InlineAdapter(raises=httpx.ConnectTimeout("")), NOW, no_sleep, no_sleep)
    state = session.get(PortalState, "linkedin")
    assert state.health == "error" and state.last_error == "ConnectTimeout"


async def test_linkedin_post_uses_normal_scoring(session, profile_row):
    def post(pid, text):
        return posting(pid, portal="linkedin_posts", title="Hiring", company=f"Co{pid}", work_mode=None,
                       exp_min=None, exp_max=None, skills=(), description=text, found_via="linkedin_post",
                       url=f"https://www.linkedin.com/posts/{pid}", external_url=f"https://www.linkedin.com/posts/{pid}",
                       invite=InviteInfo("form", "linkedin_post", f"https://www.linkedin.com/posts/{pid}", text, None))

    old = post("P3", "We're hiring a Data Scientist with Machine Learning").__class__(
        **{**post("P3", "We're hiring a Data Scientist with Machine Learning").__dict__,
           "posted_at": NOW - timedelta(days=30)})
    posts = [post("P1", "We're hiring a plumber"), post("P2", "We're hiring a Machine Learning engineer"), old]
    cands, stats = select_new_matches(session, posts, [spec(id=1, min_score=10)], NOW)
    assert [c.posting.portal_job_id for c in cands] == ["P2"]
    assert cands[0].match.score < 100 and stats["filtered"] == 2 and "invites_marked" not in stats


async def test_post_duplicate_is_not_absorbed(session, profile_row):
    from jobapp.ingest import absorb_invite  # noqa: F401

    stored = posting("S1", company="Acme Health", title="Data Scientist")
    c = select_new_matches(session, [stored], [spec(id=1)], NOW)[0][0]
    from jobapp.ingest import store_match

    store_match(session, c, DETAIL, NOW)
    post = posting("P9", portal="linkedin_posts", company="Acme Health", title="Data Scientist",
                   found_via="linkedin_post", description="Machine Learning Data Scientist",
                   invite=InviteInfo("form", "linkedin_post", "https://f.example.com", "m", None))
    cands, stats = select_new_matches(session, [post], [spec(id=1)], NOW)
    assert cands == [] and stats["duplicate"] == 1 and "invites_marked" not in stats
    assert session.get(Application, 1).job.invite_kind is None


async def test_source_reschedule_uses_fixed_interval(engine, monkeypatch):
    async def noop(*a, **k):
        return {}

    monkeypatch.setattr(scanner, "run_scan", noop)
    monkeypatch.setattr(scanner, "now_utc", lambda: NOW)  # 11:30 IST, active (naukri hours)
    adapters = {"naukri": FakeAdapter(), "linkedin": _InlineAdapter(), "careers": _InlineAdapter(name="careers")}
    sched = ScanScheduler(lambda: Session(engine), adapters, random.Random(1))
    sched._scheduler.start()
    try:
        await sched._run("linkedin")
        await sched._run("careers")
        with Session(engine) as s:
            assert s.get(PortalState, "linkedin").next_scan_at == NOW + ACTORS["linkedin"].interval
            assert s.get(PortalState, "careers").next_scan_at == NOW + ACTORS["careers"].interval
    finally:
        sched.shutdown()


async def test_failed_source_scan_retries_sooner(engine, monkeypatch):
    async def noop(*a, **k):
        return {}

    monkeypatch.setattr(scanner, "run_scan", noop)
    monkeypatch.setattr(scanner, "now_utc", lambda: NOW)
    with Session(engine) as s:
        st = s.get(PortalState, "careers") or PortalState(portal="careers")
        st.health, st.last_error = "error", "ReadTimeout"
        s.add(st)
        s.commit()
    sched = ScanScheduler(lambda: Session(engine), {"careers": _InlineAdapter(name="careers")}, random.Random(1))
    sched._scheduler.start()
    try:
        await sched._run("careers")
        with Session(engine) as s:
            assert s.get(PortalState, "careers").next_scan_at == NOW + scanner.SOURCE_RETRY
    finally:
        sched.shutdown()


async def test_source_reschedule_outside_hours_moves_to_window_start(engine, monkeypatch):
    async def noop(*a, **k):
        return {}

    now = datetime(2026, 12, 3, 21, 30, tzinfo=timezone.utc)  # 03:00 IST: inactive
    monkeypatch.setattr(scanner, "run_scan", noop)
    monkeypatch.setattr(scanner, "now_utc", lambda: now)
    sched = ScanScheduler(lambda: Session(engine), {"naukri": FakeAdapter(), "linkedin": _InlineAdapter()},
                          random.Random(1))
    sched._scheduler.start()
    try:
        await sched._run("linkedin")
        with Session(engine) as s:
            nxt = s.get(PortalState, "linkedin").next_scan_at
        assert datetime(2026, 12, 4, 3, 30, tzinfo=timezone.utc) <= nxt <= datetime(2026, 12, 4, 3, 35, tzinfo=timezone.utc)
    finally:
        sched.shutdown()


async def test_credit_pause_survives_reschedule(engine, monkeypatch):
    now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)  # 17:30 IST
    monkeypatch.setattr(scanner, "now_utc", lambda: now)
    sched = ScanScheduler(lambda: Session(engine),
                          {"naukri": FakeAdapter(), "linkedin": _InlineAdapter(raises=ApifyCreditError("x"))},
                          random.Random(1))
    # a profile is needed for discover to run
    with Session(engine) as s:
        from jobapp.models import Profile

        s.add(Profile(name="p", keywords=["python"], locations=["Pune"], work_modes=["hybrid"]))
        s.commit()
    sched._scheduler.start()
    try:
        await sched._run("linkedin")
        with Session(engine) as s:
            nxt = s.get(PortalState, "linkedin").next_scan_at
        assert nxt >= datetime(2027, 1, 1, tzinfo=timezone.utc)
    finally:
        sched.shutdown()


async def test_source_scan_kicks_only_workday(engine, monkeypatch):
    async def noop(*a, **k):
        return {}

    monkeypatch.setattr(scanner, "run_scan", noop)
    monkeypatch.setattr(scanner, "now_utc", lambda: NOW)
    kicked = []
    adapters = {"naukri": FakeAdapter(), "workday": FakeAdapter(name="workday"), "linkedin": _InlineAdapter()}
    sched = ScanScheduler(lambda: Session(engine), adapters, random.Random(1), after_scan=kicked.append)
    sched._scheduler.start()
    try:
        await sched._run("linkedin")
    finally:
        sched.shutdown()
    assert kicked == ["linkedin", "workday"]  # linkedin: its scan can queue Easy Apply jobs


async def test_scan_now_for_source_uses_naukri_hours(engine, monkeypatch):
    sched = _sched(engine, monkeypatch, now=datetime(2026, 12, 3, 21, 30, tzinfo=timezone.utc))
    sched._adapters["linkedin"] = _InlineAdapter()
    sched._scheduler.start()
    try:
        assert sched.scan_now("linkedin") == "inactive"
    finally:
        sched.shutdown()


async def test_needs_login_on_an_apify_source_does_not_stop_discovery(session, profile_row):
    """LinkedIn's apply login (a challenge) pauses Easy Apply only; Apify discovery does not use the account."""
    session.get(PortalState, "linkedin").health = "needs_login"
    session.commit()
    adapter = _InlineAdapter([posting("L1", portal="linkedin", url="https://www.linkedin.com/jobs/view/1",
                                      external_url="https://boards.greenhouse.io/x/jobs/1")])
    stats = await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    assert stats.get("skipped") is None and adapter.calls == 1
    assert session.get(PortalState, "linkedin").health == "needs_login"  # the apply stop is not cleared


async def test_apify_source_still_skips_when_paused(session, profile_row):
    session.get(AppSettings, 1).paused = True
    session.commit()
    adapter = _InlineAdapter([posting("L1", portal="linkedin")])
    assert await run_scan(session, adapter, NOW, no_sleep, no_sleep) == {"skipped": "paused"}
    assert adapter.calls == 0


@pytest.mark.parametrize("error", [ApifyAuthError("bad token"), ApifyCreditError("no credit")])
async def test_apify_errors_do_not_overwrite_an_apply_side_needs_login(session, profile_row, error):
    from jobapp.portals.base import LINKEDIN_NEEDS_LOGIN_MESSAGE
    state = session.get(PortalState, "linkedin")
    state.health, state.last_error = "needs_login", LINKEDIN_NEEDS_LOGIN_MESSAGE
    session.commit()
    await run_scan(session, _InlineAdapter(raises=error), NOW, no_sleep, no_sleep)
    state = session.get(PortalState, "linkedin")
    assert (state.health, state.last_error) == ("needs_login", LINKEDIN_NEEDS_LOGIN_MESSAGE)


async def test_scan_now_and_scheduled_run_respect_source_pause(engine, monkeypatch):
    hooks = []
    sched = _sched(engine, monkeypatch)
    sched._after_scan = hooks.append
    sched._scheduler.start()
    try:
        with Session(engine) as s:
            s.get(PortalState, "naukri").paused = True
            s.commit()
        assert sched.scan_now("naukri") == "paused"
        await sched._run("naukri")
        assert hooks == []
    finally:
        sched.shutdown()


async def test_pause_stops_a_running_scan_at_once(engine, monkeypatch):
    started, release = asyncio.Event(), asyncio.Event()

    async def slow_scan(*a, **k):
        started.set()
        await release.wait()  # a long scan, never released
        return {}

    sched = _sched(engine, monkeypatch)
    monkeypatch.setattr(scanner, "run_scan", slow_scan)
    sched._scheduler.start()
    try:
        run = asyncio.create_task(sched._run("naukri"))
        await asyncio.wait_for(started.wait(), 2)
        assert sched.is_scanning("naukri")
        sched.halt()
        await asyncio.wait_for(run, 2)  # ends without raising
        assert not sched.is_scanning("naukri") and "naukri" not in sched._running
        assert not run.cancelled() and run.exception() is None
    finally:
        sched.shutdown()


async def test_halt_of_another_portal_leaves_the_scan_running(engine, monkeypatch):
    started, release = asyncio.Event(), asyncio.Event()

    async def slow_scan(*a, **k):
        started.set()
        await release.wait()
        return {}

    sched = _sched(engine, monkeypatch)
    monkeypatch.setattr(scanner, "run_scan", slow_scan)
    sched._scheduler.start()
    try:
        run = asyncio.create_task(sched._run("naukri"))
        await asyncio.wait_for(started.wait(), 2)
        sched.halt("workday")
        await asyncio.sleep(0.05)
        assert sched.is_scanning("naukri")
        release.set()
        await asyncio.wait_for(run, 2)
    finally:
        sched.shutdown()


class DescAdapter(FakeAdapter):
    """Workday-like: the list has titles only; the detail page has the description."""
    def __init__(self, descs, **k):
        super().__init__(name="workday", **k)
        self.descs, self.fetched = descs, []

    async def fetch_details(self, p):
        from jobapp.portals.base import JobDetail
        self.fetched.append(p.portal_job_id)
        d = self.descs[p.portal_job_id]
        if isinstance(d, Exception):
            raise d
        return JobDetail(description=d)


def _wd_title_only(req, title="Senior Data Scientist"):
    return posting(f"acme:{req}", portal="workday", title=title, skills=(), description="",
                   work_mode=None, exp_min=None, exp_max=None, location_text="Pune, India",
                   url=f"https://acme.wd3.myworkdayjobs.com/Careers/job/Pune/DS_{req}")


async def test_workday_title_only_jobs_are_scored_on_their_description(session, profile_row):
    """One keyword in the title is not enough on its own; the description decides."""
    adapter = DescAdapter({"acme:JR1": "Build Machine Learning models", "acme:JR2": "Run sales reports"},
                          postings=[_wd_title_only("JR1"), _wd_title_only("JR2", title="Lead Data Scientist")])
    stats = await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    assert [j for (j,) in session.execute(select(Job.portal_job_id))] == ["acme:JR1"]
    assert stats["new"] == 1 and stats["filtered"] == 1 and stats["filtered_by"] == {"keywords": 1}
    from jobapp.models import SeenPosting
    assert session.scalar(select(SeenPosting.reason).where(SeenPosting.portal_job_id == "acme:JR2")) == "filtered"
    await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    assert adapter.fetched == ["acme:JR1", "acme:JR2"]  # neither is fetched again


async def test_workday_title_only_job_waits_when_its_details_fail(session, profile_row):
    adapter = DescAdapter({"acme:JR1": RuntimeError("timed out")}, postings=[_wd_title_only("JR1")])
    stats = await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    assert session.scalar(select(func.count()).select_from(Job)) == 0 and stats["new"] == 0
    adapter.descs["acme:JR1"] = "Machine Learning platform"
    await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    assert session.scalar(select(func.count()).select_from(Job)) == 1


async def test_workday_title_only_job_still_needs_the_hard_rules(session, profile_row):
    wrong_city = posting("acme:JR1", portal="workday", skills=(), work_mode=None, location_text="Delhi")
    adapter = DescAdapter({}, postings=[wrong_city])
    stats = await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    assert stats["filtered"] == 1 and stats["filtered_by"] == {"location": 1} and adapter.fetched == []


async def test_scan_runs_the_adapters_closed_sweep_and_counts_it(session, profile_row):
    class Sweeping(FakeAdapter):
        swept = 0

        async def sweep_closed(self, s, now):
            self.swept += 1
            return 2

    adapter = Sweeping(postings=[posting("N1")])
    stats = await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    assert adapter.swept == 1 and stats["closed"] == 2 and stats["new"] == 1


async def test_a_failing_closed_sweep_keeps_the_scan(session, profile_row):
    class Broken(FakeAdapter):
        async def sweep_closed(self, s, now):
            raise RuntimeError("odd page")

    stats = await run_scan(session, Broken(postings=[posting("N1")]), NOW, no_sleep, no_sleep)
    assert stats["new"] == 1 and "closed" not in stats
    assert session.get(PortalState, "naukri").health == "ok"


async def test_no_closed_count_when_nothing_closed(session, profile_row):
    class Quiet(FakeAdapter):
        async def sweep_closed(self, s, now):
            return 0

    assert "closed" not in await run_scan(session, Quiet(postings=[posting("N1")]), NOW, no_sleep, no_sleep)


async def test_scan_records_recruiter_actions_from_the_applies_read(session, profile_row, make_job):
    from jobapp.models import ApplicationEvent
    from jobapp.portals.naukri.applies import RecruiterAction

    j = make_job(portal="naukri", portal_job_id="777")
    session.add(Application(job_id=j.id, status="applied"))
    session.commit()

    class Reading(FakeAdapter):
        reads = 0

        def applies_due(self, now):
            return True

        async def read_applies(self, now):
            self.reads += 1
            return [RecruiterAction("777", "viewed", NOW)]

    adapter = Reading(postings=[posting("N1")])
    stats = await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    assert adapter.reads == 1 and stats["recruiter_actions"] == 1
    assert session.scalars(select(ApplicationEvent.kind).where(ApplicationEvent.kind == "viewed")).all() == ["viewed"]


async def test_a_failing_applies_read_keeps_the_scan(session, profile_row):
    class Broken(FakeAdapter):
        def applies_due(self, now):
            return True

        async def read_applies(self, now):
            raise PortalError("applies page returned HTTP 500")

    stats = await run_scan(session, Broken(postings=[posting("N1")]), NOW, no_sleep, no_sleep)
    assert stats["new"] == 1 and stats["applies_error"] == "applies page returned HTTP 500"


async def test_scan_stores_inbox_messages_and_skips_read_conversations(session, profile_row):
    from jobapp.models import PortalMessage
    from jobapp.portals.instahyre.inbox import Conversation, InboxMessage

    conv = Conversation("c1", "J1", "O1", "Acme", "Data Scientist", "k1")

    class Inbox(FakeAdapter):
        known = None

        def inbox_due(self, now):
            return True

        async def read_inbox(self, now, known_keys):
            self.known = set(known_keys)
            return [] if ("c1", "k1") in known_keys else [InboxMessage("m1", conv, "Riya", "Hi", "Fill this", (), NOW)]

    adapter = Inbox(postings=[posting("N1")])
    stats = await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    assert stats["messages"] == 1 and session.scalar(select(PortalMessage.text)) == "Fill this"
    stats = await run_scan(session, adapter, NOW, no_sleep, no_sleep)
    assert adapter.known == {("c1", "k1")} and "messages" not in stats


async def test_a_failing_inbox_read_keeps_the_scan(session, profile_row):
    class Broken(FakeAdapter):
        def inbox_due(self, now):
            return True

        async def read_inbox(self, now, known_keys):
            raise PortalError("Inbox returned HTTP 500")

    stats = await run_scan(session, Broken(postings=[posting("N1")]), NOW, no_sleep, no_sleep)
    assert stats["new"] == 1 and stats["inbox_error"] == "Inbox returned HTTP 500"


def test_the_login_warning_names_its_own_site():
    from jobapp.portals.base import LINKEDIN_NEEDS_LOGIN_MESSAGE
    from jobapp.scanner import needs_login_message
    assert needs_login_message("instahyre") == "Instahyre login expired — log in on the Mac"
    assert needs_login_message("naukri") == "Naukri login expired — log in on the Mac"
    assert needs_login_message("linkedin") == LINKEDIN_NEEDS_LOGIN_MESSAGE

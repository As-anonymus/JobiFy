import asyncio
import random
from datetime import datetime, timedelta, timezone

import pytest
from helpers import NOW, FakeApplyAdapter, RecordingBrowser
from sqlalchemy import select
from sqlalchemy.orm import Session

from jobapp import apply_queue, db
from jobapp.answers import Question
from jobapp.apply_queue import ApplyQueue
from jobapp.locks import PortalLocks
from jobapp.models import (AnswerEntry, AppSettings, Application, ApplicationEvent, Job, PortalSettings,
                           PortalState)
from jobapp.portals.base import ApplyResult, PortalNeedsLogin

NIGHT = datetime(2026, 12, 3, 21, 30, tzinfo=timezone.utc)  # 03:00 IST Dec 4


@pytest.fixture
def at(monkeypatch):
    def set_now(now):
        monkeypatch.setattr(apply_queue, "now_utc", lambda: now)

    set_now(NOW)  # 11:30 IST, inside active hours
    return set_now


@pytest.fixture
def make_queue(engine, tmp_path, at):
    def make(adapter=None, engine_=None, **kw):
        q = ApplyQueue(lambda: Session(engine_ or engine), {"naukri": adapter or FakeApplyAdapter()},
                       PortalLocks(), random.Random(1), screenshots_dir=tmp_path / "shots", **kw)
        q.scheduled = []
        q._schedule = lambda portal, run_at: q.scheduled.append((portal, run_at))
        return q

    return make


def _events(session, app_id, kind=None):
    session.expire_all()
    stmt = select(ApplicationEvent).where(ApplicationEvent.application_id == app_id)
    if kind:
        stmt = stmt.where(ApplicationEvent.kind == kind)
    return session.scalars(stmt.order_by(ApplicationEvent.id)).all()


def _status(session, app):
    session.expire_all()
    return session.get(Application, app.id).status


async def test_applies_highest_priority_first(session, make_application, make_queue):
    low = make_application(status="queued", score=90)
    high_score = make_application(status="queued", score=95)
    tapped = make_application(status="queued", score=40)
    tapped.priority = True
    session.commit()
    adapter = FakeApplyAdapter()
    q = make_queue(adapter)
    for _ in range(3):
        session.get(PortalState, "naukri").next_apply_at = None
        session.commit()
        await q._run("naukri")
    assert adapter.applied == [tapped.job_id, high_score.job_id, low.job_id]


async def test_applied_records_event_and_usage(session, make_application, make_queue):
    entry = session.scalar(select(AnswerEntry).where(AnswerEntry.label == "Notice period"))
    entry.answer = "30 days"
    session.commit()
    app = make_application(status="queued")
    resolved = []
    adapter = FakeApplyAdapter([ApplyResult("applied", used_entry_ids=(entry.id,))],
                               on_apply=lambda job, bank: resolved.append(
                                   bank.resolve(Question("What is your notice period?")).value))
    await make_queue(adapter)._run("naukri")
    assert _status(session, app) == "applied"
    [ev] = _events(session, app.id, "applied")
    assert ev.source == "naukri" and ev.at == NOW
    assert session.get(AnswerEntry, entry.id).usage_count == 1
    assert resolved == ["30 days"]  # the adapter got a bank built from the saved entries


async def test_needs_answer_saves_questions(session, make_application, make_queue):
    app = make_application(status="queued")
    questions = (Question("Expected CTC?", "number"), Question("Shift?", "choice", ("Day", "Night")))
    await make_queue(FakeApplyAdapter([ApplyResult("needs_answer", questions=questions)]))._run("naukri")
    session.expire_all()
    row = session.get(Application, app.id)
    assert row.status == "needs_answer"
    assert row.pending_questions == [{"text": "Expected CTC?", "kind": "number", "options": []},
                                     {"text": "Shift?", "kind": "choice", "options": ["Day", "Night"]}]
    [ev] = _events(session, app.id, "needs_answer")
    assert ev.detail == "Expected CTC?" and ev.source == "naukri"


async def test_failed_saves_reason_and_screenshot(session, make_application, make_queue, tmp_path):
    app = make_application(status="queued")
    result = ApplyResult("failed", reason="Unexpected form", screenshot=b"\x89PNG fake")
    await make_queue(FakeApplyAdapter([result]))._run("naukri")
    session.expire_all()
    row = session.get(Application, app.id)
    assert row.status == "failed" and row.last_error == "Unexpected form"
    expected = tmp_path / "shots" / f"{app.id}-{int(NOW.timestamp())}.png"
    assert row.screenshot_path == str(expected) and expected.read_bytes() == b"\x89PNG fake"
    [ev] = _events(session, app.id, "failed")
    assert ev.detail == "Unexpected form"


async def test_login_wall_requeues_and_stops_portal(session, make_application, make_queue):
    app = make_application(status="queued")
    other = make_application(status="queued")
    adapter = FakeApplyAdapter([PortalNeedsLogin()])
    q = make_queue(adapter)
    await q._run("naukri")
    assert _status(session, app) == "queued" and _status(session, other) == "queued"
    [ev] = _events(session, app.id, "requeued")
    assert ev.detail == "login required"
    assert _events(session, app.id, "failed") == []
    state = session.get(PortalState, "naukri")
    assert state.health == "needs_login"
    assert ApplyQueue.wait_reason(session, "naukri") == "Log in to Naukri on the Mac"
    # the portal stays stopped: the next run does not touch the adapter or reschedule
    state.next_apply_at = None
    session.commit()
    q.scheduled.clear()
    await q._run("naukri")
    assert adapter.applied == [app.job_id] and q.scheduled == []


async def test_cap_and_hours_and_pause_hold_queue(session, make_application, make_queue, at):
    app = make_application(status="queued")
    adapter = FakeApplyAdapter()
    q = make_queue(adapter)
    assert ApplyQueue.wait_reason(session, "naukri") is None
    assert ApplyQueue.queued_count(session, "naukri") == 1

    # paused: held, nothing scheduled (resume kicks the queue)
    session.get(AppSettings, 1).paused = True
    session.commit()
    await q._run("naukri")
    assert _status(session, app) == "queued" and q.scheduled == []
    assert ApplyQueue.wait_reason(session, "naukri") == "Paused"
    session.get(AppSettings, 1).paused = False
    session.commit()

    # outside active hours: held until the next active start (09:00-09:05 IST = 03:30-03:35 UTC)
    at(NIGHT)
    await q._run("naukri")
    assert _status(session, app) == "queued"
    [(_, run_at)] = q.scheduled
    assert datetime(2026, 12, 4, 3, 30, tzinfo=timezone.utc) <= run_at <= datetime(2026, 12, 4, 3, 35, tzinfo=timezone.utc)
    assert ApplyQueue.wait_reason(session, "naukri") == "Outside active hours"
    q.scheduled.clear()

    # daily cap: automated applies count, the manual "mark applied" does not
    at(NOW)
    session.get(PortalSettings, "naukri").daily_apply_cap = 2
    session.commit()
    make_application(status="applied", events=[("applied", NOW - timedelta(hours=1))])  # source naukri
    manual = make_application(status="applied")
    session.add(ApplicationEvent(application_id=manual.id, kind="applied", source="manual", at=NOW))
    make_application(status="applied", events=[("applied", NOW - timedelta(days=1))])  # yesterday
    session.commit()
    assert ApplyQueue.wait_reason(session, "naukri") is None
    make_application(status="applied", events=[("applied", NOW - timedelta(minutes=5))])
    assert ApplyQueue.wait_reason(session, "naukri") == "Daily cap reached"
    await q._run("naukri")
    assert _status(session, app) == "queued" and adapter.applied == []
    [(_, run_at)] = q.scheduled  # tomorrow 09:00-09:05 IST
    assert datetime(2026, 12, 5, 3, 30, tzinfo=timezone.utc) <= run_at <= datetime(2026, 12, 5, 3, 35, tzinfo=timezone.utc)


async def test_gap_sets_next_apply_at_within_range(session, make_application, make_queue):
    make_application(status="queued")
    make_application(status="queued")
    adapter = FakeApplyAdapter()
    q = make_queue(adapter)
    await q._run("naukri")
    session.expire_all()
    nxt = session.get(PortalState, "naukri").next_apply_at
    assert NOW + timedelta(seconds=45) <= nxt <= NOW + timedelta(seconds=180)
    assert q.scheduled == [("naukri", nxt)]  # one job still queued
    # a run that fires before the gap has passed only reschedules
    q.scheduled.clear()
    await q._run("naukri")
    assert len(adapter.applied) == 1
    assert q.scheduled == [("naukri", nxt)] and ApplyQueue.queued_count(session, "naukri") == 1


async def test_gap_settings_used_and_no_reschedule_when_queue_empty(session, make_application, make_queue):
    ps = session.get(PortalSettings, "naukri")
    ps.gap_min_seconds, ps.gap_max_seconds = 60, 61
    session.commit()
    make_application(status="queued")
    q = make_queue()
    await q._run("naukri")
    session.expire_all()
    nxt = session.get(PortalState, "naukri").next_apply_at
    assert NOW + timedelta(seconds=60) <= nxt <= NOW + timedelta(seconds=61)
    assert q.scheduled == []


async def test_stale_applying_requeued_on_start(session, make_application, make_queue):
    stale = make_application(status="applying")
    q = make_queue()
    q.start()
    try:
        assert _status(session, stale) == "queued"
        [ev] = _events(session, stale.id, "requeued")
        assert ev.source == "system"
        assert q.scheduled == [("naukri", NOW)]
    finally:
        q.shutdown()


async def test_kick_schedules_at_next_apply_at_or_now(session, make_queue):
    q = make_queue()
    q.kick("naukri")
    session.get(PortalState, "naukri").next_apply_at = NOW + timedelta(seconds=90)
    session.commit()
    q.kick("naukri")
    q.kick("workday")  # no applying adapter: ignored
    assert q.scheduled == [("naukri", NOW), ("naukri", NOW + timedelta(seconds=90))]


async def test_kick_now_ignores_the_gap_and_reruns_after_a_run_in_flight(session, make_queue):
    # A take-over: the owner is waiting on the phone, so it never waits out the 5-15 min gap.
    q = make_queue()
    session.get(PortalState, "naukri").next_apply_at = NOW + timedelta(seconds=600)
    session.commit()
    q.kick("naukri", now=True)
    assert q.scheduled == [("naukri", NOW)] and "naukri" not in q._kick_after
    q._running.add("naukri")  # an apply is in flight: its run skips the new one, so rerun right after
    q.kick("naukri", now=True)
    assert "naukri" in q._kick_after and "naukri" in q._skip_gap


async def test_job_applied_once_when_tapped_twice(tmp_path, at):
    # A file database, so a separate connection sees only what the worker committed.
    engine = db.make_engine(f"sqlite:///{tmp_path / 'q.db'}")
    db.init_db(engine)
    with Session(engine) as s:
        job = Job(portal="naukri", portal_job_id="X1", title="DS", company="Acme", url="https://x", dedupe_key="k")
        s.add(job)
        s.flush()
        app = Application(job_id=job.id, status="queued", score=90)
        s.add(app)
        later = Job(portal="naukri", portal_job_id="X2", title="DS", company="Beta", url="https://y", dedupe_key="k2")
        s.add(later)
        s.flush()
        s.add(Application(job_id=later.id, status="queued", score=50))
        s.commit()
        app_id, job_id = app.id, job.id
    seen = []

    def on_apply(job, bank):
        with Session(engine) as other:
            seen.append(other.get(Application, app_id).status)

    gate = asyncio.Event()
    adapter = FakeApplyAdapter(gate=gate, on_apply=on_apply)
    q = ApplyQueue(lambda: Session(engine), {"naukri": adapter}, PortalLocks(), random.Random(1),
                   screenshots_dir=tmp_path / "shots")
    q._schedule = lambda portal, run_at: None
    first = asyncio.create_task(q._run("naukri"))
    second = asyncio.create_task(q._run("naukri"))
    await asyncio.sleep(0.05)
    assert q.is_applying("naukri") and adapter.applied == [job_id]  # one apply in flight, not two
    gate.set()
    await asyncio.gather(first, second)
    # and a third run right after: the job is applied, and the gap holds the next one back
    await q._run("naukri")
    assert adapter.applied == [job_id]
    assert seen == ["applying"]  # committed before apply was awaited
    assert not q.is_applying("naukri")
    with Session(engine) as s:
        assert s.get(Application, app_id).status == "applied"
        kinds = s.scalars(select(ApplicationEvent.kind).where(ApplicationEvent.application_id == app_id)).all()
        assert kinds.count("applied") == 1
    engine.dispose()


async def test_apply_waits_for_portal_lock(session, make_application, make_queue):
    make_application(status="queued")
    adapter = FakeApplyAdapter()
    q = make_queue(adapter)
    lock = q._locks.get("naukri")
    async with lock:  # e.g. a scan is using the portal's browser
        task = asyncio.create_task(q._run("naukri"))
        await asyncio.sleep(0.05)
        assert adapter.applied == []
    await task
    assert len(adapter.applied) == 1


class _Hang(FakeApplyAdapter):
    async def apply(self, job, bank):
        self.applied.append(job.id)
        await asyncio.Event().wait()


async def test_timeout_fails_job_and_drops_browser(session, make_application, make_queue):
    app = make_application(status="queued")
    browser = RecordingBrowser()
    q = make_queue(_Hang(), browser=browser, apply_timeout=0.05)
    await asyncio.wait_for(q._run("naukri"), timeout=5)
    session.expire_all()
    row = session.get(Application, app.id)
    assert row.status == "failed" and row.last_error.startswith("Unexpected error: ")
    assert "timed out" in row.last_error
    assert browser.dropped == ["naukri"]
    assert not q.is_applying("naukri")
    assert session.get(PortalState, "naukri").next_apply_at is not None


async def test_unexpected_exception_fails_job(session, make_application, make_queue):
    app = make_application(status="queued")
    await make_queue(FakeApplyAdapter([RuntimeError("selector vanished")]))._run("naukri")
    session.expire_all()
    row = session.get(Application, app.id)
    assert row.status == "failed" and row.last_error == "Unexpected error: selector vanished"
    [ev] = _events(session, app.id, "failed")
    assert ev.detail == row.last_error


def test_default_apply_timeout_is_5_minutes():
    assert apply_queue.APPLY_TIMEOUT_SECONDS == 5 * 60


async def test_adapter_own_timeout_is_an_ordinary_temporary_error(session, make_application, make_queue):
    app = make_application(status="queued")
    browser = RecordingBrowser()
    q = make_queue(FakeApplyAdapter([TimeoutError("page.goto: Timeout 30000ms exceeded")]), browser=browser)
    await q._run("naukri")
    session.expire_all()
    row = session.get(Application, app.id)
    assert (row.status, row.auto_retries) == ("queued", 1) and row.last_error == "The page didn't respond in time"
    assert browser.dropped == []


async def test_stop_during_apply_leaves_applying_and_start_requeues(session, make_application, make_queue):
    app = make_application(status="queued")
    q = make_queue(FakeApplyAdapter(gate=asyncio.Event()))  # blocks until stopped
    q.start()
    task = asyncio.create_task(q._run("naukri"))
    await asyncio.sleep(0.05)
    assert q.is_applying("naukri")
    await asyncio.wait_for(q.stop(), timeout=5)
    assert task.done() and not q.is_applying("naukri") and not q._scheduler.running
    assert _status(session, app) == "applying"
    assert _events(session, app.id, "failed") == []

    fresh = make_queue()
    fresh.start()
    try:
        assert _status(session, app) == "queued"
        assert [e.source for e in _events(session, app.id, "requeued")] == ["system"]
    finally:
        await fresh.stop()


async def test_start_requeues_before_starting_scheduler(make_queue):
    q = make_queue()

    def boom():
        raise RuntimeError("database is locked")

    q._requeue_stale = boom
    with pytest.raises(RuntimeError):
        q.start()
    assert not q._scheduler.running


async def test_record_failure_fails_job_and_keeps_gap(session, make_application, make_queue):
    from sqlalchemy.exc import OperationalError

    app = make_application(status="queued", score=90)
    make_application(status="queued", score=10)
    q = make_queue()

    def broken_record(*a, **k):
        raise OperationalError("UPDATE", {}, Exception("database is locked"))

    q._record = broken_record
    await q._run("naukri")
    session.expire_all()
    row = session.get(Application, app.id)
    assert row.status == "failed"
    assert row.last_error.startswith("Unexpected error: could not record result: ")
    assert "database is locked" in row.last_error and "(outcome: applied)" in row.last_error
    [ev] = _events(session, app.id, "failed")
    assert ev.detail == row.last_error
    nxt = session.get(PortalState, "naukri").next_apply_at
    assert NOW + timedelta(seconds=45) <= nxt <= NOW + timedelta(seconds=180)
    assert q.scheduled == [("naukri", nxt)]  # the other job is still queued


async def test_bank_build_failure_fails_job(session, make_application, make_queue, monkeypatch):
    app = make_application(status="queued")
    adapter = FakeApplyAdapter()

    def boom(entries):
        raise ValueError("bad alias data")

    monkeypatch.setattr(apply_queue, "AnswerBank", boom)
    await make_queue(adapter)._run("naukri")
    session.expire_all()
    row = session.get(Application, app.id)
    assert row.status == "failed" and row.last_error == "Unexpected error: bad alias data"
    assert adapter.applied == [] and session.get(PortalState, "naukri").next_apply_at is not None


# --- circuit breaker ---------------------------------------------------------------------------

async def _run_n(session, q, n):
    for _ in range(n):
        session.get(PortalState, "naukri").next_apply_at = None
        session.commit()
        await q._run("naukri")


async def test_three_portal_failures_in_a_row_stop_the_portal(session, make_application, make_queue):
    apps = [make_application(status="queued", score=100 - i) for i in range(4)]
    adapter = FakeApplyAdapter([RuntimeError("Chrome failed to launch"),
                                ApplyResult("failed", reason="Unexpected apply response (HTTP 500)"),
                                ApplyResult("failed", reason="Could not open the job page: no Apply button")])
    q = make_queue(adapter)
    await _run_n(session, q, 2)
    assert session.get(PortalState, "naukri").health == "ok"
    await _run_n(session, q, 1)
    session.expire_all()
    state = session.get(PortalState, "naukri")
    assert state.health == "error"
    assert state.last_error == "Stopped after 3 failures in a row: Could not open the job page: no Apply button"
    assert [_status(session, a) for a in apps] == ["failed", "failed", "failed", "queued"]
    assert ApplyQueue.wait_reason(session, "naukri") == state.last_error
    # held: the next run neither applies nor reschedules
    q.scheduled.clear()
    await _run_n(session, q, 1)
    assert len(adapter.applied) == 3 and q.scheduled == [] and _status(session, apps[3]) == "queued"


async def test_success_resets_and_job_specific_failures_do_not_count(session, make_application, make_queue):
    for i in range(7):
        make_application(status="queued", score=100 - i)
    unexpected = ApplyResult("failed", reason="Unexpected error: boom")
    adapter = FakeApplyAdapter([unexpected, unexpected, ApplyResult("applied"), unexpected, unexpected,
                                ApplyResult("failed", reason="Apply button says 'Apply on company site'"),
                                ApplyResult("failed", reason="Could not answer 'x' (unsupported input)")])
    q = make_queue(adapter)
    await _run_n(session, q, 7)
    session.expire_all()
    assert session.get(PortalState, "naukri").health == "ok" and len(adapter.applied) == 7


def test_portal_failure_classification():
    from jobapp.apply_queue import is_portal_failure

    for reason in ("Unexpected error: x", "No apply response from Naukri", "Could not open the job page: y",
                   "Unexpected apply response (HTTP 500)", "Unexpected apply response",
                   "Apply took longer than 240 s"):
        assert is_portal_failure(reason)
    for reason in ("Apply button says 'x'", "Redirects to company site", "Chatbot re-asked 'q' (answer rejected?)",
                   "Could not answer 'q' (unsupported input)"):
        assert not is_portal_failure(reason)


async def test_scan_does_not_clear_a_stopped_portal(session, profile_row):
    from helpers import FakeAdapter
    from jobapp.portals.base import PortalError
    from jobapp.scanner import run_scan

    stopped = "Stopped after 3 failures in a row: Unexpected error: x"
    state = session.get(PortalState, "naukri")

    async def no_delay():
        pass

    for adapter in (FakeAdapter(), FakeAdapter(raises=PortalError("search returned HTTP 500"))):
        state.health, state.last_error = "error", stopped
        session.commit()
        await run_scan(session, adapter, NOW, no_delay, no_delay)
        session.expire_all()
        assert adapter.calls == 1
        assert (state.health, state.last_error) == ("error", stopped)
    # an ordinary scan error is still cleared by the next good scan
    state.health, state.last_error = "error", "search returned HTTP 500"
    session.commit()
    await run_scan(session, FakeAdapter(), NOW, no_delay, no_delay)
    session.expire_all()
    assert state.health == "ok"


# --- shutdown and housekeeping -----------------------------------------------------------------

async def test_run_after_stop_does_nothing(session, make_application, make_queue):
    app = make_application(status="queued")
    adapter = FakeApplyAdapter()
    q = make_queue(adapter)
    await q.stop()
    await q._run("naukri")  # e.g. a scheduler job that fired while shutting down
    assert adapter.applied == [] and _status(session, app) == "queued"


async def test_stop_is_bounded_when_a_run_ignores_cancellation(make_queue, monkeypatch):
    monkeypatch.setattr(apply_queue, "STOP_TIMEOUT_SECONDS", 0.1)
    q = make_queue()
    release = asyncio.Event()

    async def stubborn():
        while not release.is_set():
            try:
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                pass  # swallows cancellation

    task = asyncio.create_task(stubborn())
    q._tasks.add(task)
    await asyncio.sleep(0)
    await asyncio.wait_for(q.stop(), timeout=5)  # returns after STOP_TIMEOUT_SECONDS
    assert not task.done()
    release.set()
    task.cancel()
    await task


async def test_start_prunes_old_screenshots(session, make_application, make_queue, tmp_path):
    import os

    shots = tmp_path / "shots"
    shots.mkdir()
    old, new = shots / "1-old.png", shots / "2-new.png"
    old.write_bytes(b"png")
    new.write_bytes(b"png")
    os.utime(old, (NOW.timestamp() - 31 * 86400,) * 2)
    os.utime(new, (NOW.timestamp() - 29 * 86400,) * 2)
    a_old, a_new = make_application(status="failed"), make_application(status="failed")
    a_old.screenshot_path, a_new.screenshot_path = str(old), str(new)
    session.commit()
    q = make_queue()
    q.start()
    try:
        assert not old.exists() and new.exists()
        session.expire_all()
        assert session.get(Application, a_old.id).screenshot_path is None
        assert session.get(Application, a_new.id).screenshot_path == str(new)
    finally:
        await q.stop()


async def test_failed_commit_counts_the_job_once(session, make_application, make_queue, monkeypatch):
    for i in range(3):
        make_application(status="queued", score=100 - i)
    unexpected = ApplyResult("failed", reason="Unexpected error: boom")
    q = make_queue(FakeApplyAdapter([unexpected, unexpected, unexpected]))
    real_gap = q._next_gap
    calls = []

    def flaky_gap(ps):  # runs after the outcome is noted, before the commit
        calls.append(1)
        if len(calls) == 1:  # the first job's recording fails: _record_failure records it instead
            raise RuntimeError("database is locked")
        return real_gap(ps)

    monkeypatch.setattr(q, "_next_gap", flaky_gap)
    await _run_n(session, q, 2)
    session.expire_all()
    assert len(q._failure_streak["naukri"]) == 2 and session.get(PortalState, "naukri").health == "ok"
    await _run_n(session, q, 1)
    session.expire_all()
    assert session.get(PortalState, "naukri").health == "error"


async def test_queue_routes_naukri_workday_job_to_workday_adapter_and_cap(session, make_application, tmp_path, at):
    plain = make_application(status="queued", score=10)
    h1 = make_application(status="queued", score=90)
    h2 = make_application(status="queued", score=80)
    for h in (h1, h2):
        h.job.external_kind = "workday"
        h.job.external_url = "https://acme.wd3.myworkdayjobs.com/en-US/Careers/job/Pune/DS_JR1"
    session.get(PortalSettings, "workday").daily_apply_cap = 1
    session.commit()
    naukri, workday = FakeApplyAdapter(), FakeApplyAdapter(name="workday")
    q = ApplyQueue(lambda: Session(session.get_bind()), {"naukri": naukri, "workday": workday},
                   PortalLocks(), random.Random(1), screenshots_dir=tmp_path / "shots")
    q._schedule = lambda portal, run_at: None
    assert q.queued_count(session, "workday") == 2 and q.queued_count(session, "naukri") == 1
    await q._run("naukri")
    assert naukri.applied == [plain.job_id]  # the handoff jobs never go to the Naukri adapter
    await q._run("workday")
    assert workday.applied == [h1.job_id]
    [ev] = _events(session, h1.id, "applied")
    assert ev.source == "workday"
    # Workday's own cap (1) is spent, so the second handoff job waits; Naukri's cap is untouched.
    session.get(PortalState, "workday").next_apply_at = None
    session.commit()
    await q._run("workday")
    assert workday.applied == [h1.job_id] and _status(session, h2) == "queued"
    assert ApplyQueue.wait_reason(session, "workday") == apply_queue.CAP_REACHED


def test_apply_portal_and_label():
    from types import SimpleNamespace as J

    from jobapp.portals.base import apply_portal
    assert apply_portal(J(portal="naukri", external_kind="workday")) == "workday"
    assert apply_portal(J(portal="naukri", external_kind="other")) == "naukri"
    assert apply_portal(J(portal="naukri", external_kind=None)) == "naukri"
    assert apply_portal(J(portal="workday", external_kind=None)) == "workday"


async def test_failed_saves_page_html_next_to_the_screenshot(session, make_application, make_queue, tmp_path):
    app = make_application(status="queued")
    result = ApplyResult("failed", reason="x", screenshot=b"\x89PNG", page_html="<html>dom</html>")
    await make_queue(FakeApplyAdapter([result]))._run("naukri")
    base = tmp_path / "shots" / f"{app.id}-{int(NOW.timestamp())}"
    assert base.with_suffix(".png").read_bytes() == b"\x89PNG"
    assert base.with_suffix(".html").read_text() == "<html>dom</html>"


async def test_needs_answer_saves_page_html_without_a_screenshot(session, make_application, make_queue, tmp_path):
    from jobapp.answers import Question

    app2 = make_application(status="queued")
    result = ApplyResult("needs_answer", questions=(Question("Shift?"),), page_html="<html>q</html>")
    await make_queue(FakeApplyAdapter([result]))._run("naukri")
    html = tmp_path / "shots" / f"{app2.id}-{int(NOW.timestamp())}.html"
    assert html.read_text() == "<html>q</html>"
    assert not html.with_suffix(".png").exists()


async def test_start_prunes_old_page_html(make_queue, tmp_path):
    import os

    shots = tmp_path / "shots"
    shots.mkdir()
    old, new = shots / "1-old.html", shots / "2-new.html"
    old.write_text("x")
    new.write_text("y")
    os.utime(old, (NOW.timestamp() - 31 * 86400,) * 2)
    q = make_queue()
    q.start()
    try:
        assert not old.exists() and new.exists()
    finally:
        await q.stop()


WD_URL = "https://acme.wd3.myworkdayjobs.com/en-US/Careers/job/Pune/DS_JR1"


def _li_queue(session, tmp_path, linkedin, workday=None):
    adapters = {"linkedin": linkedin, **({"workday": workday} if workday else {})}
    q = ApplyQueue(lambda: Session(session.get_bind()), adapters, PortalLocks(), random.Random(1),
                   screenshots_dir=tmp_path / "shots")
    q.scheduled = []
    q._schedule = lambda portal, run_at: q.scheduled.append((portal, run_at))
    return q


def _li_app(make_application, **kw):
    app = make_application(status="queued", **kw)
    app.job.portal = "linkedin"
    app.job.external_kind = "other"
    app.job.external_url = "https://www.linkedin.com/jobs/view/4000000003"
    return app


async def test_external_result_hands_workday_to_workday_queue(session, make_application, tmp_path, at):
    app = _li_app(make_application)
    session.commit()
    li = FakeApplyAdapter([ApplyResult("failed", reason="Not Easy Apply", external_url=WD_URL)], name="linkedin")
    q = _li_queue(session, tmp_path, li, FakeApplyAdapter(name="workday"))
    await q._run("linkedin")
    session.expire_all()
    app = session.get(Application, app.id)
    assert app.status == "queued" and app.job.external_kind == "workday" and app.job.external_url == WD_URL
    assert app.last_error == ""
    assert q.queued_count(session, "workday") == 1 and q.queued_count(session, "linkedin") == 0
    assert any(p == "workday" for p, _ in q.scheduled)  # the Workday queue is kicked
    assert session.get(PortalState, "linkedin").health == "ok"


async def test_closed_job_is_skipped_not_failed(session, make_application, tmp_path, at):
    from jobapp.portals.closed import CLOSED_REASON

    app = _li_app(make_application)
    session.commit()
    li = FakeApplyAdapter([ApplyResult("failed", reason=CLOSED_REASON, closed=True)], name="linkedin")
    q = _li_queue(session, tmp_path, li, FakeApplyAdapter(name="workday"))
    await q._run("linkedin")
    session.expire_all()
    app = session.get(Application, app.id)
    assert app.status == "skipped" and app.last_error == CLOSED_REASON
    assert [e.kind for e in app.events][-1] == "skipped"


async def test_external_result_other_becomes_company_site(session, make_application, tmp_path, at):
    app = _li_app(make_application)
    session.commit()
    url = "https://jobs.globex.com/careers/1234567"
    li = FakeApplyAdapter([ApplyResult("failed", reason="Not Easy Apply", external_url=url)], name="linkedin")
    q = _li_queue(session, tmp_path, li)
    await q._run("linkedin")
    session.expire_all()
    app = session.get(Application, app.id)
    assert app.status == "matched" and app.job.external_url == url and app.job.external_kind == "other"
    assert app.last_error == "Not Easy Apply \u2014 apply on the company site"
    assert q.queued_count(session, "linkedin") == 0


async def test_linkedin_daily_cap_respected(session, make_application, tmp_path, at):
    apps = [_li_app(make_application, score=90 - i) for i in range(12)]
    session.commit()
    li = FakeApplyAdapter(name="linkedin")
    q = _li_queue(session, tmp_path, li)
    for _ in range(12):
        session.get(PortalState, "linkedin").next_apply_at = None
        session.commit()
        await q._run("linkedin")
    assert len(li.applied) == 10
    assert ApplyQueue.wait_reason(session, "linkedin") == apply_queue.CAP_REACHED
    assert q.queued_count(session, "linkedin") == 2


async def test_queued_linkedin_job_without_adapter_waits(session, make_application, make_queue):
    app = _li_app(make_application)
    session.commit()
    q = make_queue()  # naukri only: no LinkedIn adapter yet
    q.kick("linkedin")
    await q._run("linkedin")
    assert q.scheduled == [] and _status(session, app) == "queued"
    assert _events(session, app.id, "failed") == []


async def test_linkedin_challenge_stops_linkedin_applying_and_the_queue_skips_it(session, make_application, tmp_path, at):
    app = _li_app(make_application)
    session.commit()
    li = FakeApplyAdapter([PortalNeedsLogin()], name="linkedin")
    q = _li_queue(session, tmp_path, li)
    await q._run("linkedin")
    session.expire_all()
    assert session.get(PortalState, "linkedin").health == "needs_login"
    assert session.get(Application, app.id).status == "queued"
    msg = "LinkedIn needs you to sign in or verify \u2014 open the app's LinkedIn window"
    assert ApplyQueue.wait_reason(session, "linkedin") == msg
    assert session.get(PortalState, "linkedin").last_error == msg
    session.get(PortalState, "linkedin").next_apply_at = None
    session.commit()
    await q._run("linkedin")
    assert li.applied == [app.job_id]  # the second run never reached the adapter


async def test_unconfirmed_submit_counts_toward_cap_is_terminal_and_trips_the_breaker(session, make_application, tmp_path, at):
    reason = "Submitted \u2014 no confirmation seen; check LinkedIn's Applied jobs"
    apps = [_li_app(make_application, score=90 - i) for i in range(4)]
    session.commit()
    li = FakeApplyAdapter([ApplyResult("failed", reason=reason)] * 4, name="linkedin")
    q = _li_queue(session, tmp_path, li)
    for _ in range(3):
        session.get(PortalState, "linkedin").next_apply_at = None
        session.commit()
        await q._run("linkedin")
    session.expire_all()
    assert apply_queue.applied_today(session, "linkedin", NOW) == 3  # counted although never "applied"
    failed = [a for a in apps if session.get(Application, a.id).status == "failed"]
    assert len(failed) == 3 and all(session.get(Application, a.id).last_error == reason for a in failed)
    assert session.get(PortalState, "linkedin").health == "error"  # three in a row stop the queue
    assert len(li.applied) == 3


def _mail_ready(session, make_application, emails):
    from jobapp.models import Mail, Profile

    session.get(AppSettings, 1).mail_enabled = True
    profile = Profile(name="P", email_template="Hi {name}")
    session.add(profile)
    session.flush()
    app = make_application(status="queued", profile=profile)
    app.job.emails = list(emails)
    session.commit()
    return app, Mail


async def test_applied_result_queues_recruiter_mail(session, make_application, make_queue):
    app, Mail = _mail_ready(session, make_application, ["rec@acme.test"])
    await make_queue(FakeApplyAdapter([ApplyResult("applied")]))._run("naukri")
    session.expire_all()
    mail = session.scalar(select(Mail).where(Mail.application_id == app.id))
    assert mail is not None and mail.to_addr == "rec@acme.test" and mail.state == "pending" and mail.source == "auto"


async def test_applied_result_without_emails_queues_no_mail(session, make_application, make_queue):
    app, Mail = _mail_ready(session, make_application, [])
    await make_queue(FakeApplyAdapter([ApplyResult("applied")]))._run("naukri")
    session.expire_all()
    assert session.scalar(select(Mail)) is None and _status(session, app) == "applied"


async def test_hand_off_queues_recruiter_mail(session, make_application, make_queue):
    app, Mail = _mail_ready(session, make_application, ["rec@acme.test"])
    result = ApplyResult("failed", reason="Apply on company site", external_url="https://careers.example.com/j/1")
    await make_queue(FakeApplyAdapter([result]))._run("naukri")
    session.expire_all()
    assert session.scalar(select(Mail).where(Mail.application_id == app.id)) is not None


async def test_sent_back_to_review_notifies(session, make_application, tmp_path, at, monkeypatch):
    from jobapp import push
    calls = []
    monkeypatch.setattr(push, "notify", lambda *a, **k: calls.append(a))
    app = _li_app(make_application)
    session.commit()
    url = "https://jobs.example.com/job/1"
    li = FakeApplyAdapter([ApplyResult("failed", reason="Not Easy Apply", external_url=url)], name="linkedin")
    await _li_queue(session, tmp_path, li)._run("linkedin")
    assert [c[0] for c in calls] == ["sent_back"]
    assert calls[0][1] == "Sent back to Review" and "company site" in calls[0][2] and calls[0][3] == "/review"


async def test_a_refused_workday_password_notifies_once(session, make_application, make_queue, monkeypatch):
    from jobapp import push
    from jobapp.workday_accounts import SAVE_HINT
    calls = []
    monkeypatch.setattr(push, "notify", lambda *a, **k: calls.append(a[0]))
    make_application(status="queued")
    await make_queue(FakeApplyAdapter([ApplyResult("failed", reason="Workday sign-in failed for Acme: Wrong password")]))._run("naukri")
    assert calls == ["needs_answer"]
    app = make_application(status="queued")
    state = session.get(PortalState, "naukri")
    state.next_apply_at = None
    session.commit()
    await make_queue(FakeApplyAdapter([ApplyResult("failed", reason=f"Workday sign-in failed for Acme: {SAVE_HINT}")]))._run("naukri")
    session.expire_all()
    assert _status(session, app) == "needs_answer" and calls == ["needs_answer"]


async def test_scan_error_does_not_hold_applies(session, make_application, make_queue, at):
    """A failed scan (the network dropped) says nothing about applying: the queue goes on.
    Only the apply circuit breaker's stop holds it."""
    app = make_application(status="queued")
    adapter = FakeApplyAdapter()
    q = make_queue(adapter)
    state = session.get(PortalState, "naukri")
    state.health, state.last_error = "error", "navigation failed: Page.goto: net::ERR_INTERNET_DISCONNECTED"
    session.commit()
    assert ApplyQueue.wait_reason(session, "naukri") is None
    await q._run("naukri")
    assert adapter.applied == [app.job_id]
    state.health, state.last_error = "error", "Stopped after 3 failures in a row: No apply response"
    session.commit()
    assert ApplyQueue.wait_reason(session, "naukri") == state.last_error


async def test_external_result_greenhouse_hands_off_to_greenhouse(session, make_application, tmp_path, at):
    from sqlalchemy import select

    from jobapp.models import GreenhouseCompany

    app = _li_app(make_application)
    session.commit()
    url = "https://boards.greenhouse.io/globex/jobs/1234567"
    li = FakeApplyAdapter([ApplyResult("failed", reason="Not Easy Apply", external_url=url)], name="linkedin")
    q = _li_queue(session, tmp_path, li)
    await q._run("linkedin")
    session.expire_all()
    app = session.get(Application, app.id)
    # queued automatically for Easy Apply, and Greenhouse auto-apply is off: it waits in Review
    assert app.status == "matched" and app.job.external_kind == "greenhouse"
    assert session.scalars(select(GreenhouseCompany.token)).all() == ["globex"]


async def test_external_result_greenhouse_stays_queued_when_the_owner_queued_it(session, make_application, tmp_path, at):
    from jobapp.models import ApplicationEvent

    app = _li_app(make_application)
    session.add(ApplicationEvent(application_id=app.id, kind="queued", source="owner", at=NOW))
    session.commit()
    url = "https://boards.greenhouse.io/globex/jobs/1234567"
    li = FakeApplyAdapter([ApplyResult("failed", reason="Not Easy Apply", external_url=url)], name="linkedin")
    await _li_queue(session, tmp_path, li)._run("linkedin")
    session.expire_all()
    assert session.get(Application, app.id).status == "queued"


async def test_a_failure_with_a_browser_call_log_is_saved_as_one_plain_line(session, make_application, make_queue):
    app = make_application(status="queued")
    raw = ("Unexpected error: Locator.click: Timeout 5000ms exceeded.\nCall log:\n"
           "  - waiting for locator(\"div.chatbot_Drawer\")\n")
    await make_queue(FakeApplyAdapter([ApplyResult("failed", reason=raw, screenshot=b"png")]))._run("naukri")
    session.expire_all()
    plain = "A button on the page couldn't be clicked (something covered it or it didn't respond)"
    assert session.get(Application, app.id).last_error == plain
    [ev] = _events(session, app.id, "failed")
    assert ev.detail == plain



# --- graceful failures (docs/superpowers/specs/2026-12-14-graceful-failures-design.md) ---
TEMP = ApplyResult("failed", reason="No apply response from Naukri")


async def test_a_temporary_failure_is_retried_quietly_twice_then_fails(session, make_application, make_queue, at):
    app = make_application(status="queued")
    q = make_queue(FakeApplyAdapter([TEMP, TEMP, TEMP]))
    await _run_n(session, q, 1)
    session.expire_all()
    row = session.get(Application, app.id)
    assert (row.status, row.auto_retries, row.retry_at) == ("queued", 1, NOW + timedelta(minutes=10))
    assert _events(session, app.id, "failed") == [] and len(_events(session, app.id, "retry_later")) == 1
    await _run_n(session, q, 1)  # not before its time
    assert _status(session, app) == "queued" and session.get(Application, app.id).auto_retries == 1
    assert q.scheduled[-1] == ("naukri", NOW + timedelta(minutes=10))  # wakes for the retry
    at(NOW + timedelta(minutes=10))
    await _run_n(session, q, 1)
    session.expire_all()
    row = session.get(Application, app.id)
    assert (row.status, row.auto_retries, row.retry_at) == ("queued", 2, NOW + timedelta(minutes=40))
    at(NOW + timedelta(minutes=40))
    await _run_n(session, q, 1)
    session.expire_all()
    row = session.get(Application, app.id)
    assert (row.status, row.auto_retries, row.retry_at) == ("failed", 0, None)
    assert row.last_error == "Tried 3 times: No apply response from Naukri"
    assert session.get(PortalState, "naukri").health == "ok"


async def test_needs_you_goes_to_needs_answer_and_not_applicable_is_skipped(session, make_application, make_queue):
    hp = make_application(status="queued", score=90)
    li = make_application(status="queued", score=80)
    q = make_queue(FakeApplyAdapter([ApplyResult("failed", reason="HP needs: Are you located in US?"),
                                     ApplyResult("failed", reason="Not Easy Apply")]))
    await _run_n(session, q, 2)
    session.expire_all()
    a, b = session.get(Application, hp.id), session.get(Application, li.id)
    assert (a.status, a.pending_questions, a.last_error) == ("needs_answer", [], "HP needs: Are you located in US?")
    assert (b.status, b.last_error) == ("skipped", "Not Easy Apply")


async def test_one_job_failing_again_and_again_never_stops_the_site(session, make_application, make_queue):
    app = make_application(status="queued")
    boom = ApplyResult("failed", reason="Unexpected error: boom")
    q = make_queue(FakeApplyAdapter([boom, boom, boom]))
    for _ in range(3):
        await _run_n(session, q, 1)
        session.expire_all()
        row = session.get(Application, app.id)
        row.status = "queued"  # the owner taps Retry
        session.commit()
    assert session.get(PortalState, "naukri").health == "ok"


async def test_a_job_the_owner_skips_just_as_the_robot_picks_it_up_is_not_applied(session, make_application, make_queue):
    """The robot claims a job only while it is still queued: a Skip in between wins."""
    from sqlalchemy import event, text
    from sqlalchemy.orm import Session as OrmSession

    app = make_application(status="queued")
    adapter = FakeApplyAdapter([ApplyResult("applied")])
    q = make_queue(adapter)
    engine = session.get_bind()
    fired = []

    def owner_skips(state):  # just before the robot's claim is written, the owner's Skip lands
        if state.is_update and not fired:
            fired.append(1)
            with engine.begin() as conn:
                conn.execute(text("update applications set status='skipped' where id=:i"), {"i": app.id})

    event.listen(OrmSession, "do_orm_execute", owner_skips)
    try:
        await _run_n(session, q, 1)
    finally:
        event.remove(OrmSession, "do_orm_execute", owner_skips)
    session.expire_all()
    assert session.get(Application, app.id).status == "skipped"
    assert len(adapter.results) == 1  # the robot never applied


# --- Watchdog (live 2026-12-19: a Workday run hung for an hour; every later run, a Take over too, was skipped) ---

class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


async def _until(cond, tries=200):
    for _ in range(tries):
        if cond():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition never became true")


async def test_watchdog_frees_a_run_stuck_waiting_for_the_browser_lock(session, make_application, make_queue):
    make_application(status="queued")
    q = make_queue(FakeApplyAdapter())
    clock = _Clock()
    q._monotonic = clock
    lock = q._locks.get("naukri")
    await lock.acquire()  # a hung scan holds the portal's browser
    task = asyncio.create_task(q._run("naukri"))
    await _until(lambda: "naukri" in q._running)
    assert q.check_stuck() == []  # still within the limit
    clock.t += apply_queue.LOCK_WAIT_LIMIT_SECONDS + 1
    assert q.check_stuck() == ["naukri"]
    await asyncio.wait_for(task, 2)
    assert "naukri" not in q._running
    assert q.scheduled and q.scheduled[-1][0] == "naukri"  # tries again shortly
    lock.release()


async def test_watchdog_fails_a_stuck_apply_and_never_retries_it(session, make_application, make_queue):
    app = make_application(status="queued")
    q = make_queue(FakeApplyAdapter(gate=asyncio.Event()))  # the apply never returns
    clock = _Clock()
    q._monotonic = clock
    task = asyncio.create_task(q._run("naukri"))
    await _until(lambda: _status(session, app) == "applying")
    clock.t += apply_queue.RUN_LIMIT_SECONDS + 1
    assert q.check_stuck() == ["naukri"]
    await asyncio.wait_for(task, 2)
    session.expire_all()
    stuck = session.get(Application, app.id)
    assert stuck.status == "failed"  # it may have been sent: never queued again by itself
    assert "stuck" in (stuck.last_error or "").lower()
    assert [e.kind for e in _events(session, app.id, "failed")] == ["failed"]
    assert "naukri" not in q._running and q.scheduled[-1][0] == "naukri"


async def test_an_app_update_holds_new_applications(session, make_application, make_queue):
    app = make_application(status="queued")
    adapter = FakeApplyAdapter()
    updating = [True]
    q = make_queue(adapter, updating=lambda: updating[0])
    await q._run("naukri")
    assert adapter.applied == [] and _status(session, app) == "queued"
    assert q.scheduled and q.scheduled[-1][0] == "naukri"  # it looks again in a minute
    updating[0] = False
    session.get(PortalState, "naukri").next_apply_at = None
    session.commit()
    await q._run("naukri")
    assert adapter.applied == [app.job_id]


async def test_a_lost_connection_never_stops_the_site(session, make_application, make_queue, is_online):
    """Apply failures while this computer is offline are not the site's: the queue waits and no stop is counted."""
    for i in range(4):
        make_application(status="queued", score=100 - i)
    adapter = FakeApplyAdapter([ApplyResult("failed", reason="Unexpected error: x")] * 4)
    q = make_queue(adapter)
    seen = []
    q.on_offline = lambda: seen.append(1)
    is_online.value = False
    await _run_n(session, q, 4)
    session.expire_all()
    state = session.get(PortalState, "naukri")
    assert (state.health, state.last_error) == ("offline", "No internet, waiting")
    assert len(adapter.applied) == 1 and seen == [1]  # the other jobs wait for the connection
    assert q._failure_streak.get("naukri", []) == []

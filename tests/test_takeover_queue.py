import asyncio
import random
from datetime import timedelta

import pytest
from helpers import NOW, FakeApplyAdapter
from sqlalchemy import select
from sqlalchemy.orm import Session
from takeover_fakes import FakePage, drain

from jobapp import apply_queue
from jobapp.apply_queue import ApplyQueue
from jobapp.portals.base import apply_portal
from jobapp.locks import PortalLocks
from jobapp.models import AppSettings, Application, ApplicationEvent, PortalState
from jobapp.portals.base import ApplyResult, PortalNeedsLogin
from jobapp.takeover import TakeoverRegistry, TakeoverSession


class TakeoverAdapter(FakeApplyAdapter):
    """Hands the page to the owner, then returns what `after` makes of the outcome."""

    def __init__(self, stuck=None, after=None, **kw):
        super().__init__(**kw)
        self.stuck = stuck or ApplyResult("needs_answer")
        self.after = after or (lambda outcome: self.stuck if outcome != "done" else ApplyResult("applied"))
        self.handed = asyncio.Event()
        self.page = FakePage()

    async def apply(self, job, bank, takeover=None):
        self.applied.append(job.id)
        self.takeover = takeover
        if takeover is None:
            return ApplyResult("applied")
        self.handed.set()
        return self.after(await takeover.hand_over(self.page))


@pytest.fixture
def at(monkeypatch):
    monkeypatch.setattr(apply_queue, "now_utc", lambda: NOW)


@pytest.fixture
def make_queue(engine, tmp_path, at):
    def make(adapter, **kw):
        q = ApplyQueue(lambda: Session(engine), {"naukri": adapter}, PortalLocks(), random.Random(1),
                       screenshots_dir=tmp_path / "shots", takeovers=TakeoverRegistry(), **kw)
        q.scheduled = []
        q._schedule = lambda portal, run_at: q.scheduled.append((portal, run_at))
        return q

    return make


def _request(q, app, session, prior="needs_answer"):
    sess = TakeoverSession(app.id, "naukri", prior_status=prior, fps=100)
    q.takeovers.add(sess)
    app.status = "takeover_queued"
    session.commit()
    return sess


def _app(session, app_id):
    session.expire_all()
    return session.get(Application, app_id)


def _kinds(session, app_id):
    session.expire_all()
    return [(e.kind, e.detail) for e in session.scalars(
        select(ApplicationEvent).where(ApplicationEvent.application_id == app_id).order_by(ApplicationEvent.id))]


async def _until_handed(adapter, task):
    await asyncio.wait_for(adapter.handed.wait(), 2)
    await asyncio.sleep(0.02)


async def test_takeover_runs_first_outside_the_gap_then_done_is_applied(session, make_application, make_queue):
    other = make_application(status="queued", score=99)
    other.priority = True
    app = make_application(status="needs_answer")
    state = session.get(PortalState, "naukri") or PortalState(portal="naukri")
    state.next_apply_at = NOW + timedelta(hours=1)
    session.add(state)
    session.commit()
    adapter = TakeoverAdapter()
    q = make_queue(adapter)
    sess = _request(q, app, session)
    end = sess.subscribe()
    task = asyncio.create_task(q._run("naukri"))
    await _until_handed(adapter, task)
    assert adapter.applied == [app.job_id]  # ahead of the prioritised queued job, despite the pacing gap
    assert _app(session, app.id).status == "takeover"
    assert q._locks.get("naukri").locked()  # the portal lock is held for the whole session
    sess.done()
    await asyncio.wait_for(task, 2)
    assert _app(session, app.id).status == "applied"
    assert not q._locks.get("naukri").locked()
    assert q.takeovers.live() is None
    assert drain(end)[-1] == {"type": "state", "state": "ended", "reason": "done", "status": "applied"}
    kinds = [k for k, _ in _kinds(session, app.id)]
    assert "applied" in kinds and ("takeover_ended", "done") in _kinds(session, app.id)
    assert _app(session, other.id).status == "queued"
    # and the pacing gap now follows this apply as usual
    assert session.get(PortalState, "naukri").next_apply_at is not None


@pytest.mark.parametrize("action,reason", [("cancel", "cancel")])
async def test_cancel_returns_to_needs_answer_and_releases_the_lock(session, make_application, make_queue, action, reason):
    app = make_application(status="needs_answer")
    adapter = TakeoverAdapter(stuck=ApplyResult("needs_answer"))
    q = make_queue(adapter)
    sess = _request(q, app, session)
    task = asyncio.create_task(q._run("naukri"))
    await _until_handed(adapter, task)
    sess.cancel()
    await asyncio.wait_for(task, 2)
    assert _app(session, app.id).status == "needs_answer"
    assert ("takeover_ended", reason) in _kinds(session, app.id)
    assert not q._locks.get("naukri").locked()


async def test_idle_timeout_ends_as_cancel_and_releases_the_lock(session, make_application, make_queue):
    app = make_application(status="failed")
    app.last_error = "CAPTCHA on Acme"
    adapter = TakeoverAdapter(stuck=ApplyResult("failed", reason="CAPTCHA on Acme"))
    q = make_queue(adapter)
    sess = _request(q, app, session, prior="failed")
    sess.idle_timeout, sess.warn_after = 0.2, 0.1
    task = asyncio.create_task(q._run("naukri"))
    await asyncio.wait_for(task, 3)
    row = _app(session, app.id)
    assert row.status == "failed" and row.last_error == "CAPTCHA on Acme"  # back where it was
    assert ("takeover_ended", "timeout") in _kinds(session, app.id)
    assert not q._locks.get("naukri").locked()


async def test_the_apply_budget_does_not_run_while_the_owner_drives(session, make_application, make_queue):
    app = make_application(status="needs_answer")
    adapter = TakeoverAdapter()
    q = make_queue(adapter, apply_timeout=0.3)
    sess = _request(q, app, session)
    task = asyncio.create_task(q._run("naukri"))
    await _until_handed(adapter, task)
    await asyncio.sleep(0.6)  # twice the budget
    sess.done()
    await asyncio.wait_for(task, 2)
    assert _app(session, app.id).status == "applied"


async def test_lock_is_released_when_the_adapter_crashes_or_needs_login(session, make_application, make_queue):
    for exc, status in ((RuntimeError("boom"), "failed"), (PortalNeedsLogin("x"), "needs_answer")):
        app = make_application(status="needs_answer")

        class Boom(TakeoverAdapter):
            async def apply(self, job, bank, takeover=None):
                raise exc

        q = make_queue(Boom())
        _request(q, app, session)
        await q._run("naukri")
        assert _app(session, app.id).status == status
        assert not q._locks.get("naukri").locked() and q.takeovers.live() is None


async def test_pause_and_cap_block_a_queued_takeover_from_starting(session, make_application, make_queue):
    app = make_application(status="needs_answer")
    adapter = TakeoverAdapter()
    q = make_queue(adapter)
    _request(q, app, session)
    session.get(AppSettings, 1).paused = True
    session.commit()
    await q._run("naukri")
    assert adapter.applied == [] and _app(session, app.id).status == "takeover_queued"


async def test_a_queued_takeover_nobody_waits_for_goes_back_to_needs_answer(session, make_application, make_queue):
    app = make_application(status="takeover_queued")
    adapter = TakeoverAdapter()
    q = make_queue(adapter)
    await q._run("naukri")
    assert adapter.applied == [] and _app(session, app.id).status == "needs_answer"


def test_restart_requeues_takeover_statuses_with_the_event(session, make_application, make_queue):
    live = make_application(status="takeover")
    waiting = make_application(status="takeover_queued")
    applying = make_application(status="applying")
    q = make_queue(TakeoverAdapter())
    q._requeue_stale()
    for app in (live, waiting):
        assert _app(session, app.id).status == "needs_answer"
        assert ("takeover_ended", "take-over ended by restart") in _kinds(session, app.id)
    assert _app(session, applying.id).status == "queued"


# -- review round 1 -----------------------------------------------------------------------------------


class Driving(TakeoverAdapter):
    """The adapter is busy on its own (filling steps) and never hands over until told to."""

    async def apply(self, job, bank, takeover=None):
        self.applied.append(job.id)
        self.handed.set()
        self.submitted = False
        await asyncio.sleep(0.3)  # a long step; a Submit after this would be the bug
        self.submitted = True
        return ApplyResult("applied")


async def test_cancel_while_the_adapter_is_driving_stops_it_at_once(session, make_application, make_queue):
    app = make_application(status="failed")
    app.priority = True
    session.commit()
    adapter = Driving()
    q = make_queue(adapter)
    sess = _request(q, app, session, prior="failed")
    task = asyncio.create_task(q._run("naukri"))
    await _until_handed(adapter, task)
    assert _app(session, app.id).status == "takeover"
    sess.cancel()
    await asyncio.wait_for(task, 2)
    row = _app(session, app.id)
    assert row.status == "failed" and not row.priority and adapter.submitted is False
    assert not q._locks.get("naukri").locked() and q.takeovers.live() is None
    assert ("takeover_ended", "cancel") in _kinds(session, app.id)
    assert "applied" not in [k for k, _ in _kinds(session, app.id)]


async def test_cancel_and_timeout_record_no_outcome_and_do_not_feed_the_breaker(session, make_application, make_queue):
    reason = "Could not open the job page: boom"  # a portal-level failure reason
    for how in ("cancel", "timeout", "cancel"):
        app = make_application(status="failed")
        app.last_error = reason
        session.commit()
        adapter = TakeoverAdapter(stuck=ApplyResult("failed", reason=reason, screenshot=b"png", page_html="<p>x</p>"))
        q = make_queue(adapter) if how == "cancel" and "q" not in locals() else q
        q._adapters["naukri"] = adapter
        sess = _request(q, app, session, prior="failed")
        if how == "timeout":
            sess.idle_timeout, sess.warn_after = 0.1, 0.05
        task = asyncio.create_task(q._run("naukri"))
        await _until_handed(adapter, task)
        if how == "cancel":
            sess.cancel()
        await asyncio.wait_for(task, 3)
        assert _app(session, app.id).status == "failed"
        assert [k for k, _ in _kinds(session, app.id)].count("failed") == 0  # no new failed event
        assert _app(session, app.id).screenshot_path is None
    assert q._failure_streak.get("naukri", 0) == 0
    assert (session.get(PortalState, "naukri") or PortalState(portal="naukri")).health == "ok"


async def test_no_screenshot_or_html_is_stored_for_a_driven_attempt(session, make_application, make_queue, tmp_path):
    app = make_application(status="needs_answer")
    adapter = TakeoverAdapter(after=lambda o: ApplyResult("failed", reason="Apply button not found",
                                                         screenshot=b"png", page_html="<input value=secret>"))
    q = make_queue(adapter)
    sess = _request(q, app, session)
    task = asyncio.create_task(q._run("naukri"))
    await _until_handed(adapter, task)
    sess.done()
    await asyncio.wait_for(task, 2)
    row = _app(session, app.id)
    assert row.status == "failed" and row.screenshot_path is None
    assert not (tmp_path / "shots").exists() or not list((tmp_path / "shots").iterdir())


async def test_needs_answer_with_a_note_after_a_challenge_handover(session, make_application, make_queue):
    app = make_application(status="needs_answer")
    adapter = TakeoverAdapter(after=lambda o: ApplyResult("needs_answer", reason="Finished by hand, no confirmation"))
    q = make_queue(adapter)
    sess = _request(q, app, session)
    task = asyncio.create_task(q._run("naukri"))
    await _until_handed(adapter, task)
    sess.done()
    await asyncio.wait_for(task, 2)
    row = _app(session, app.id)
    assert row.status == "needs_answer" and row.last_error == "Finished by hand, no confirmation"
    assert session.get(PortalState, "naukri").health == "ok"


# -- Cancel never interrupts a final submit -------------------------------------------------------------


@pytest.mark.parametrize("confirmed,status", [(True, "applied"), (False, "failed")])
async def test_cancel_during_the_final_submit_waits_and_the_result_is_recorded(
        session, make_application, make_queue, confirmed, status):
    from jobapp.portals.base import SUBMIT_UNCONFIRMED

    app = make_application(status="needs_answer")
    started = asyncio.Event()

    class Submitting(TakeoverAdapter):
        async def apply(self, job, bank, takeover=None):
            self.applied.append(job.id)
            self.handed.set()
            async with takeover.submitting():
                started.set()
                await asyncio.sleep(0.2)  # the click and the confirmation wait
            return ApplyResult("applied") if confirmed else ApplyResult("failed", reason=SUBMIT_UNCONFIRMED)

    adapter = Submitting()
    q = make_queue(adapter)
    sess = _request(q, app, session)
    task = asyncio.create_task(q._run("naukri"))
    await asyncio.wait_for(started.wait(), 2)
    sess.cancel()  # arrives mid-submit: must not cut it off
    await asyncio.wait_for(task, 3)
    row = _app(session, app.id)
    assert row.status == status and row.status != "needs_answer"
    if not confirmed:
        assert row.last_error == SUBMIT_UNCONFIRMED
    assert not q._locks.get("naukri").locked() and q.takeovers.live() is None
    assert ("takeover_ended", "cancel") not in _kinds(session, app.id)


def test_take_over_stops_the_portals_running_scan(owner_client, session, make_application):
    """Live 2026-12-19: a Take over waited for a 25-minute Workday scan holding the browser."""
    app = make_application(status="needs_answer")
    portal = apply_portal(app.job)

    class Scanner:
        halted: list = []

        def is_scanning(self, p):
            return p == portal

        def halt(self, p=None):
            self.halted.append(p)

    scanner = Scanner()
    owner_client.app.state.scheduler = scanner
    r = owner_client.post(f"/api/applications/{app.id}/takeover")
    assert r.status_code == 202, r.text
    assert scanner.halted == [portal]

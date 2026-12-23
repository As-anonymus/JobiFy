"""Apply worker: one queued job at a time per portal, paced, within the cap and active hours."""
from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session

from . import handoff_links, history, mailer, net, push, topics
from .answers import AnswerBank
from .browser import BrowserManager
from .host import MACHINE
from .locks import PortalLocks
from .models import (OFF_UNTIL_SET, AnswerEntry, AppSettings, Application, ApplicationEvent, Job, PortalSettings,
                     PortalState, Profile)
from .pacing import is_active, seconds_until_active
from .reasons import failure_kind, plain_reason
from .portals.base import (HANDOFF_KINDS, SUBMIT_UNCONFIRMED, ApplyResult, PortalAdapter, PortalNeedsLogin, apply_portal, external_kind,
                           routed_to,
                           supports_apply)
from .scanner import DROP_TIMEOUT_SECONDS, STOPPED_PREFIX, needs_login_message
from .takeover import TakeoverRegistry, TakeoverSession
from .timeutil import local_day_bounds, now_utc
from .workday_accounts import SAVE_HINT

log = logging.getLogger(__name__)

# One apply is a page load plus a short chatbot; past this, assume Chrome is hung.
APPLY_TIMEOUT_SECONDS = 5 * 60
# Watchdog (live 2026-12-19: a Workday run hung on a browser that never answered; every later run, a Take over
# too, was skipped for an hour). A run waiting for the portal's browser longer than the longest scan, or working
# past its apply budget plus recording, is cancelled and the portal's queue starts again.
LOCK_WAIT_LIMIT_SECONDS = 30 * 60
RUN_LIMIT_SECONDS = APPLY_TIMEOUT_SECONDS + 10 * 60
WATCHDOG_EVERY_SECONDS = 60
RESTART_AFTER_STUCK_SECONDS = 60
STUCK_REASON = "The robot got stuck while applying: check on the site whether it was sent, then Mark applied or Retry"
STOP_TIMEOUT_SECONDS = 15
SCREENSHOT_KEEP_DAYS = 30

# Circuit breaker: this many portal-level failures in a row stop the portal's queue (health "error")
# until the owner taps Resume or "logged in". Job-specific failures (the button text, a company-site
# job, a rejected answer, an unsupported input) say nothing about the portal and are not counted.
BREAKER_LIMIT = 3
PORTAL_FAILURE_PREFIXES = (SUBMIT_UNCONFIRMED, "Unexpected error", "Unexpected apply response", "No apply response",
                           "Could not open the job page", "Apply took longer than")

NOT_EASY_APPLY = "Not Easy Apply \u2014 apply on the company site"
# Quiet retries of a temporary failure: at most AUTO_RETRIES, after these delays.
AUTO_RETRIES = 2
RETRY_DELAYS = (timedelta(minutes=10), timedelta(minutes=30))
PAUSED = "Paused"
UPDATE_RECHECK_SECONDS = 60
OUTSIDE_HOURS = "Outside active hours"
CAP_REACHED = "Daily cap reached"
TAKEOVER_RESTART = "take-over ended by restart"
_CANCELLED = object()  # _apply: the owner cancelled a take-over run while the adapter was driving


def is_portal_failure(reason: str) -> bool:
    """A failure that points at the portal or the browser (Chrome launch failures surface as
    "Unexpected error: ..."), not at the job."""
    return reason.startswith(PORTAL_FAILURE_PREFIXES)


def _needs_login(portal: str) -> str:
    if portal == "linkedin":
        return needs_login_message(portal)
    return f"Log in to {portal.capitalize()} on the {MACHINE}"


def applied_today(session: Session, portal: str, now: datetime) -> int:
    """Automated applies today (local day), including a Submit LinkedIn never confirmed (it may have gone
    out). Manual "mark applied" has source "manual" and never counts."""
    start, end = local_day_bounds(now)
    return session.scalar(
        select(func.count()).select_from(ApplicationEvent).where(
            or_(ApplicationEvent.kind == "applied",
                and_(ApplicationEvent.kind == "failed", ApplicationEvent.detail == SUBMIT_UNCONFIRMED)),
            ApplicationEvent.source == portal,
            ApplicationEvent.at >= start, ApplicationEvent.at < end))


def _portal_settings(session: Session, portal: str) -> PortalSettings:
    return session.get(PortalSettings, portal) or PortalSettings(portal=portal)


def _portal_state(session: Session, portal: str) -> PortalState:
    state = session.get(PortalState, portal)
    if state is None:
        state = PortalState(portal=portal)
        session.add(state)
    return state


def _hold(session: Session, portal: str, now: datetime) -> str | None:
    """Why the portal's queue must wait right now, or None when it may apply."""
    app_settings = session.get(AppSettings, 1)
    if app_settings is not None and app_settings.paused:
        return PAUSED
    state = session.get(PortalState, portal)
    if state is not None and state.paused:
        return PAUSED
    if state is not None and state.health == "needs_login":
        return _needs_login(portal)
    # Only the apply circuit breaker's stop holds the queue. A scan error (the network dropped, a
    # search page failed) says nothing about applying, and the next good scan clears it anyway.
    if state is not None and state.health == "error" and (state.last_error or "").startswith(STOPPED_PREFIX):
        return state.last_error
    if state is not None and state.health == net.OFFLINE:  # the scheduler kicks the queue once it is back
        return net.NO_INTERNET
    ps = _portal_settings(session, portal)
    if not is_active(ps, now):
        return OUTSIDE_HOURS
    if applied_today(session, portal, now) >= ps.daily_apply_cap:
        return CAP_REACHED
    return None


SITE_NAMES = {"naukri": "Naukri", "workday": "Workday", "linkedin": "LinkedIn", "greenhouse": "Greenhouse",
              "instahyre": "Instahyre"}
APPLYING_STATUSES = ("applying", "takeover", "takeover_queued")


def hold_note(session: Session, portal: str, hold: str) -> str:
    """The Tracker's line for a site that is holding its queue: why, and what (if anything) to do."""
    ps = _portal_settings(session, portal)
    if hold == PAUSED:
        return "Paused: tap Resume on Home"
    if hold == OUTSIDE_HOURS:
        return f"Outside active hours: starts at {ps.active_start}"
    if hold == CAP_REACHED:
        return f"Daily limit of {ps.daily_apply_cap} reached: starts again tomorrow"
    if hold.startswith(STOPPED_PREFIX):
        return f"{hold.rstrip('.')}. Tap Resume on Home"
    return hold


def queue_lines(session: Session, apps: list[Application], now: datetime | None = None) -> dict[int, dict]:
    """Per queued or applying application: where it stands in its site's queue (applying now, next in line,
    on hold and why, or waiting for a quiet retry). Each site's hold and order are read once."""
    now = now or now_utc()
    holds: dict[str, str | None] = {}
    order: dict[str, dict[int, int]] = {}
    lines: dict[int, dict] = {}
    for app in apps:
        if app.status not in (*APPLYING_STATUSES, "queued"):
            continue
        portal = apply_portal(app.job)
        site = SITE_NAMES.get(portal, portal.capitalize())
        if app.status in APPLYING_STATUSES:
            lines[app.id] = {"state": "applying", "site": site}
            continue
        if portal not in holds:
            holds[portal] = _hold(session, portal, now)
        hold = holds[portal]
        retry_at = app.retry_at
        if retry_at is not None and retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=now.tzinfo)
        if hold is not None:
            lines[app.id] = {"state": "hold", "site": site, "note": hold_note(session, portal, hold)}
        elif retry_at is not None and retry_at > now:
            lines[app.id] = {"state": "retry", "site": site, "at": retry_at, "note": plain_reason(app.last_error or "")}
        else:
            if portal not in order:
                ids = session.scalars(
                    select(Application.id).join(Job, Job.id == Application.job_id)
                    .where(routed_to(portal), Application.status == "queued",
                           or_(Application.retry_at.is_(None), Application.retry_at <= now))
                    .order_by(Application.priority.desc(), Application.score.desc(), Application.id)).all()
                order[portal] = {i: n for n, i in enumerate(ids, 1)}
            position = order[portal].get(app.id)
            at = None
            if position == 1:
                state = session.get(PortalState, portal)
                nxt = state.next_apply_at if state is not None else None
                if nxt is not None and nxt.tzinfo is None:
                    nxt = nxt.replace(tzinfo=now.tzinfo)
                at = nxt if nxt is not None and nxt > now else None
            lines[app.id] = {"state": "next", "site": site, "position": position, "at": at}
    return lines


class ApplyQueue:
    def __init__(
        self,
        session_factory: Callable[[], Session],
        adapters: dict[str, PortalAdapter],
        locks: PortalLocks,
        rng: random.Random | None = None,
        *,
        screenshots_dir: Path,
        browser: BrowserManager | None = None,
        apply_timeout: float = APPLY_TIMEOUT_SECONDS,
        takeovers: TakeoverRegistry | None = None,
        updating: Callable[[], bool] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._updating = updating or (lambda: False)  # an app update is under way: start nothing new
        self._adapters = {name: a for name, a in adapters.items() if supports_apply(a)}
        self._locks = locks
        self._rng = rng or random.Random()
        self._screenshots_dir = Path(screenshots_dir)
        self._browser = browser
        self._apply_timeout = apply_timeout
        self.takeovers = takeovers if takeovers is not None else TakeoverRegistry()
        self._scheduler = AsyncIOScheduler(
            job_defaults={"misfire_grace_time": None, "coalesce": True}
        )
        self._running: set[str] = set()
        self.on_offline: Callable[[], None] | None = None  # the scheduler watches for the connection's return
        self._kick_after: set[str] = set()  # take-overs that arrived while a run was in flight
        self._skip_gap: set[str] = set()  # the owner is waiting (answered / took over): next run skips the gap
        self._applying: set[str] = set()
        self._tasks: set[asyncio.Task] = set()
        # Per portal, the different jobs that failed in a row (the stop counts jobs, not attempts).
        self._failure_streak: dict[str, list[int]] = {}
        self._stopping = False
        # Watchdog state, per portal with a run in flight: its phase ("lock", "work" or "takeover") and since when.
        self._monotonic: Callable[[], float] = time.monotonic
        self._run_limit = max(RUN_LIMIT_SECONDS, self._apply_timeout + 10 * 60)
        self._phase: dict[str, tuple[str, float]] = {}
        self._run_tasks: dict[str, asyncio.Task] = {}
        self._run_app: dict[str, int] = {}
        self._reset: set[str] = set()

    # -- lifecycle -------------------------------------------------------------------------

    def start(self) -> None:
        self._requeue_stale()  # first, so a failure here leaves no scheduler running
        try:
            self.prune_screenshots()
        except Exception:
            log.exception("pruning old screenshots failed")
        self._scheduler.start()
        self._scheduler.add_job(self._watchdog, "interval", seconds=WATCHDOG_EVERY_SECONDS, id="apply-watchdog",
                                replace_existing=True)
        for portal in self._adapters:
            self.kick(portal)

    def shutdown(self) -> None:
        if self._scheduler.running:
            self._scheduler.shutdown(wait=False)

    async def stop(self) -> None:
        """Stop scheduling and cancel any in-flight run before the browser closes.

        A cancelled apply leaves its job `applying`; the next start() requeues it.
        """
        self._stopping = True
        self.shutdown()
        tasks = [t for t in self._tasks if not t.done()]
        for t in tasks:
            t.cancel()
        # Bounded: asyncio.wait returns after the timeout even if a task swallows its cancellation
        # (wait_for around a gather would wait for the cancelled gather to finish).
        if tasks:
            _, pending = await asyncio.wait(tasks, timeout=STOP_TIMEOUT_SECONDS)
            if pending:
                log.error("apply runs did not stop within %s s", STOP_TIMEOUT_SECONDS)

    def prune_screenshots(self, keep_days: int = SCREENSHOT_KEEP_DAYS) -> int:
        """Delete failure screenshots older than `keep_days` and forget them on their applications."""
        if not self._screenshots_dir.is_dir():
            return 0
        cutoff = (now_utc() - timedelta(days=keep_days)).timestamp()
        pruned: list[str] = []
        for path in [*self._screenshots_dir.glob("*.png"), *self._screenshots_dir.glob("*.html")]:
            try:
                if path.is_file() and path.stat().st_mtime < cutoff:
                    path.unlink()
                    pruned.append(str(path))
            except OSError:
                log.warning("could not prune screenshot %s", path, exc_info=True)
        if pruned:
            with self._session_factory() as session:
                for app in session.scalars(select(Application).where(Application.screenshot_path.in_(pruned))):
                    app.screenshot_path = None
                session.commit()
        return len(pruned)

    def _requeue_stale(self) -> None:
        """Nothing is applying at startup, so an `applying` row was cut off by a restart."""
        with self._session_factory() as session:
            now = now_utc()
            for app in session.scalars(select(Application).where(Application.status == "applying")).all():
                app.status, app.updated_at = "queued", now
                session.add(ApplicationEvent(application_id=app.id, kind="requeued", source="system",
                                             detail="server restarted", at=now))
            # A take-over cannot outlive the process (its page and session are gone): back to the owner.
            for app in session.scalars(select(Application).where(
                    Application.status.in_(("takeover", "takeover_queued")))).all():
                # A company-site take over (never queued, status "takeover") goes back to Review as matched.
                site = app.status == "takeover" and app.job.external_kind == "other"
                app.status, app.updated_at = ("matched" if site else "needs_answer"), now
                session.add(ApplicationEvent(application_id=app.id, kind="takeover_ended", source="system",
                                             detail=TAKEOVER_RESTART, at=now))
            session.commit()

    # -- public API --------------------------------------------------------------------------

    def kick(self, portal: str, *, now: bool = False) -> None:
        """Run the portal's queue now, or when the gap since the last apply has passed. `now`: the owner
        is waiting (a take-over, or questions just answered): the next run skips the gap once and starts
        at once, or straight after the run in flight. Pause, active hours and the daily cap still apply."""
        if portal not in self._adapters:
            return
        run_at = now_utc()
        if now:
            self._skip_gap.add(portal)  # the next run ignores the pacing gap once
            if portal in self._running:
                self._kick_after.add(portal)
            self._schedule(portal, run_at)
            return
        try:
            with self._session_factory() as session:
                state = session.get(PortalState, portal)
                if state is not None and state.next_apply_at is not None:
                    run_at = max(run_at, state.next_apply_at)
        except Exception:
            log.exception("reading the %s apply gap failed; kicking now (the run re-checks it)", portal)
        self._schedule(portal, run_at)

    def is_applying(self, portal: str) -> bool:
        return portal in self._applying

    def any_applying(self) -> bool:
        return bool(self._applying)

    @staticmethod
    def queued_count(session: Session, portal: str) -> int:
        return session.scalar(
            select(func.count()).select_from(Application).join(Job, Job.id == Application.job_id)
            .where(routed_to(portal), Application.status == "queued"))

    @staticmethod
    def wait_reason(session: Session, portal: str) -> str | None:
        return _hold(session, portal, now_utc())

    # -- worker ------------------------------------------------------------------------------

    def _schedule(self, portal: str, run_at: datetime) -> None:
        self._scheduler.add_job(
            self._run, "date", run_date=run_at, args=[portal], id=f"apply-{portal}", replace_existing=True
        )

    async def _run(self, portal: str) -> None:
        # `_running` drops a second run while one is in flight; the lock keeps the scanner
        # and the queue off the portal's browser at the same time.
        if self._stopping or portal in self._running or portal not in self._adapters:
            return  # (a portal without an adapter, e.g. LinkedIn before its adapter exists, just waits)
        self._running.add(portal)
        task = asyncio.current_task()
        self._tasks.add(task)
        self._run_tasks[portal] = task
        self._phase[portal] = ("lock", self._monotonic())
        try:
            async with self._locks.get(portal):
                self._phase[portal] = ("work", self._monotonic())
                with self._session_factory() as session:
                    next_at = await self._attempt(session, portal)
            if next_at is not None:
                self._schedule(portal, next_at)
        except asyncio.CancelledError:
            if portal not in self._reset:
                raise  # shutdown
            task.uncancel()
            await self._after_stuck(portal)
        except Exception:
            # The scanner kicks the queue after every scan, so a crashed run is picked up again.
            log.exception("apply run for %s crashed", portal)
        finally:
            self._running.discard(portal)
            self._tasks.discard(task)
            self._run_tasks.pop(portal, None)
            self._phase.pop(portal, None)
            self._run_app.pop(portal, None)
            self._reset.discard(portal)
            if portal in self._kick_after and not self._stopping:
                self._kick_after.discard(portal)  # a take-over arrived mid-run: pick it up now
                self._schedule(portal, now_utc())

    async def _attempt(self, session: Session, portal: str) -> datetime | None:
        """Apply to at most one job. Returns when the queue should run next, or None."""
        now = now_utc()
        ps = _portal_settings(session, portal)
        if self._updating():  # the app restarts soon: an application cut off mid-submit can't be retried safely
            return now + timedelta(seconds=UPDATE_RECHECK_SECONDS)
        hold = _hold(session, portal, now)
        if hold == OUTSIDE_HOURS:
            return now + timedelta(seconds=seconds_until_active(ps, now, self._rng))
        if hold == CAP_REACHED:
            _, day_end = local_day_bounds(now)
            return day_end + timedelta(seconds=seconds_until_active(ps, day_end, self._rng))
        if hold is not None:  # paused, needs login or stopped: resume / login-ok kick the queue again
            return None
        state = _portal_state(session, portal)

        # A take-over runs ahead of everything else on the portal and outside the pacing gap (the hold
        # above still applies: pause, hours and the daily cap block it from starting).
        app = session.scalar(
            select(Application).join(Job, Job.id == Application.job_id)
            .where(routed_to(portal), Application.status == "takeover_queued")
            .order_by(Application.updated_at, Application.id).limit(1))
        takeover = None
        if app is not None:
            takeover = self.takeovers.get(app.id)
            if takeover is None or takeover.ended:  # nobody is waiting for it any more
                app.status, app.updated_at = (takeover.prior_status if takeover else "needs_answer"), now
                session.add(ApplicationEvent(application_id=app.id, kind="takeover_ended", source="system",
                                             detail="take-over request lost", at=now))
                session.commit()
                return now
        else:
            if state.next_apply_at is not None and state.next_apply_at > now and portal not in self._skip_gap:
                return state.next_apply_at
            self._skip_gap.discard(portal)
            app = session.scalar(
                select(Application).join(Job, Job.id == Application.job_id)
                .where(routed_to(portal), Application.status == "queued",
                       or_(Application.retry_at.is_(None), Application.retry_at <= now))
                .order_by(Application.priority.desc(), Application.score.desc(), Application.id)
                .limit(1))
            if app is None:  # only jobs waiting for a quiet retry (or none): wake for the first of them
                return session.scalar(
                    select(func.min(Application.retry_at)).join(Job, Job.id == Application.job_id)
                    .where(routed_to(portal), Application.status == "queued", Application.retry_at > now))
        app_id = app.id
        # Claimed only while it is still in the status it was found in: an owner's Skip a moment ago wins.
        claimed = session.execute(
            update(Application).where(Application.id == app_id, Application.status == app.status)
            .values(status="takeover" if takeover else "applying", updated_at=now)
            .execution_options(synchronize_session=False)).rowcount
        session.commit()  # committed before the apply is awaited, so nothing else can pick this job
        if not claimed:
            return now  # look again for the next job

        # From here on every exit except cancellation (shutdown; start() requeues) leaves the job
        # out of `applying`.
        self._applying.add(portal)
        self._run_app[portal] = app_id
        if takeover is not None:
            self._phase[portal] = ("takeover", self._monotonic())  # the owner drives: never cut short
        try:
            result = await self._apply(session, portal, app_id, takeover)
        finally:
            self._applying.discard(portal)
            self._phase[portal] = ("work", self._monotonic())
        if isinstance(result, ApplyResult) and result.external_url:
            # "Apply on company site" that is really Workday / Greenhouse: hand it to that robot.
            company = session.scalar(select(Job.company).join(Application).where(Application.id == app_id)) or ""
            url = await handoff_links.canonical(result.external_url, company)
            if url != result.external_url:
                result = replace(result, external_url=url)

        dropped = (isinstance(result, ApplyResult) and result.outcome == "failed" and not result.closed
                   and not result.external_url and await net.caused_by_drop(result.reason))
        if takeover is not None and (result is _CANCELLED or takeover.reason in ("cancel", "timeout")):
            # Cancel / idle timeout: back to the status it had, with nothing recorded as an outcome
            # (no failure event, no breaker streak, no screenshot) and the pacing gap untouched.
            self._restore_takeover(session, app, takeover)
            self._end_takeover(takeover, app.status)
            return state.next_apply_at or now_utc() if self.queued_count(session, portal) else None
        try:
            self._record(session, portal, app, result, takeover=takeover)
            if dropped:  # not the site's failure: it never counts towards stopping it
                streak = self._failure_streak.get(portal, [])
                if state.health == "ok":
                    state.health, state.last_error = net.OFFLINE, net.NO_INTERNET
            else:
                streak = self._note_outcome(state, result, app_id)
            state.next_apply_at = self._next_gap(ps)
            session.commit()
            # Only once committed: if the commit fails, _record_failure counts this job instead.
            self._failure_streak[portal] = streak
            if dropped and self.on_offline is not None:
                self.on_offline()
            handed = external_kind(result.external_url) if result is not None else None
            if handed in HANDOFF_KINDS:
                self.kick(handed)  # a job handed off to Workday / Greenhouse is waiting there
            self._end_takeover(takeover, app.status)
        except Exception as e:
            log.exception("recording the result for application %s failed", app_id)
            session.rollback()
            self._end_takeover(takeover, "failed")
            return self._record_failure(portal, app_id, result, e)
        return state.next_apply_at if self.queued_count(session, portal) else None

    def _note_outcome(self, state: PortalState, result: ApplyResult | None, app_id: int) -> list[int]:
        """The portal's new run of different jobs with portal-level failures in a row (the caller stores
        it once its commit succeeds); at BREAKER_LIMIT jobs stop the portal on `state`. A success (or a
        question for the owner, which also means the apply flow works) resets it. A temporary failure,
        or the same job failing again, leaves it as it is."""
        current = self._failure_streak.get(state.portal, [])
        if result is None:  # login wall: the portal is already stopped as needs_login
            return current
        if result.outcome in ("applied", "needs_answer"):
            return []
        if (result.outcome != "failed" or not is_portal_failure(result.reason)
                or failure_kind(result.reason, state.portal) != "broken" or app_id in current):
            return current
        streak = [*current, app_id]
        if len(streak) >= BREAKER_LIMIT:
            log.error("stopping %s applies after %s failures in a row", state.portal, len(streak))
            state.health = "error"
            state.last_error = plain_reason(f"{STOPPED_PREFIX} {len(streak)} failures in a row: {result.reason}")
            streak = []
        return streak

    def _next_gap(self, ps: PortalSettings) -> datetime:
        return now_utc() + timedelta(seconds=self._rng.uniform(ps.gap_min_seconds, ps.gap_max_seconds))

    def _record_failure(self, portal: str, app_id: int, result: ApplyResult | None,
                        error: Exception) -> datetime | None:
        """Fallback when recording failed: mark the job failed in a fresh session and keep the gap."""
        outcome = "needs_login" if result is None else result.outcome
        reason = f"Unexpected error: could not record result: {error} (outcome: {outcome})"
        with self._session_factory() as session:
            now = now_utc()
            app = session.get(Application, app_id)
            app.status, app.last_error, app.updated_at = "failed", reason, now
            session.add(ApplicationEvent(application_id=app_id, kind="failed", source=portal, detail=reason, at=now))
            state = _portal_state(session, portal)
            streak = self._note_outcome(state, ApplyResult("failed", reason=reason), app_id)
            state.next_apply_at = self._next_gap(_portal_settings(session, portal))
            session.commit()
            self._failure_streak[portal] = streak
            return state.next_apply_at if self.queued_count(session, portal) else None

    @staticmethod
    def _restore_takeover(session: Session, app: Application, takeover: TakeoverSession) -> None:
        now = now_utc()
        app.status, app.updated_at, app.priority = takeover.prior_status, now, False
        session.add(ApplicationEvent(application_id=app.id, kind="takeover_ended", source="owner",
                                     detail=takeover.reason or "cancel", at=now))
        session.commit()

    def _end_takeover(self, takeover: TakeoverSession | None, status: str) -> None:
        if takeover is not None:
            self.takeovers.drop(takeover.app_id)
            takeover.close(status)

    async def _apply(self, session: Session, portal: str, app_id: int,
                     takeover: TakeoverSession | None = None) -> ApplyResult | None:
        """The adapter's result; None when the portal hit a login wall."""
        budget = asyncio.timeout(self._apply_timeout)
        try:
            job = session.get(Application, app_id).job
            bank = AnswerBank(session.scalars(select(AnswerEntry)).all(), history.load(session), topics.load(session, job))
            async with budget as deadline:
                if takeover is None:
                    return await self._adapters[portal].apply(job, bank)
                takeover.bind_task(asyncio.current_task())  # an owner's Cancel while the adapter drives
                takeover.watch(deadline)  # the time the owner drives does not count against the budget
                return await self._adapters[portal].apply(job, bank, takeover=takeover)
        except PortalNeedsLogin:
            return None
        except asyncio.CancelledError:
            if takeover is not None and takeover.stop_requested:
                asyncio.current_task().uncancel()
                return _CANCELLED  # type: ignore[return-value]
            raise
        except TimeoutError as e:
            if not budget.expired():  # raised by the adapter itself, not our budget
                return self._unexpected(portal, app_id, e)
            log.error("apply to application %s on %s timed out after %ss", app_id, portal, self._apply_timeout)
            await self._drop_browser(portal)
            return ApplyResult("failed", reason=f"Unexpected error: apply timed out after {self._apply_timeout:g} s")
        except Exception as e:
            return self._unexpected(portal, app_id, e)

    @staticmethod
    def _unexpected(portal: str, app_id: int, e: Exception) -> ApplyResult:
        log.error("apply to application %s on %s crashed", app_id, portal, exc_info=e)
        return ApplyResult("failed", reason=f"Unexpected error: {str(e) or type(e).__name__}")

    def _record(self, session: Session, portal: str, app: Application, result: ApplyResult | None,
                *, takeover: TakeoverSession | None = None) -> None:
        now = now_utc()
        app.updated_at = now
        app.retry_at = None
        kind_of = (failure_kind(result.reason, portal) if result is not None and result.outcome == "failed"
                   and not result.closed and not result.external_url else None)
        if kind_of == "temporary" and takeover is None and app.auto_retries < AUTO_RETRIES:
            app.auto_retries += 1
            app.status, app.retry_at = "queued", now + RETRY_DELAYS[app.auto_retries - 1]
            app.last_error = plain_reason(result.reason)
            log.info("application %s: retrying at %s after: %s", app.id, app.retry_at, result.reason)
            session.add(ApplicationEvent(application_id=app.id, kind="retry_later", source=portal,
                                         detail=app.last_error, at=now))
            return
        if kind_of == "temporary":
            result = replace(result, reason=f"Tried {app.auto_retries + 1} times: {plain_reason(result.reason)}")
        elif kind_of == "needs_you":
            result = replace(result, outcome="needs_answer", questions=())
        elif kind_of == "not_applicable":
            result = replace(result, closed=True)  # Skipped, like a closed job
        app.auto_retries = 0
        if result is not None and result.reason:
            short = plain_reason(result.reason)
            if short != result.reason:  # the card gets one plain line; the full text stays in the log
                log.info("application %s: %s", app.id, result.reason)
                result = replace(result, reason=short)
        # The page held whatever the owner typed: no screenshot or HTML of an attempt they drove.
        handed = takeover is not None and takeover.handed_over
        if result is None:
            app.status = "needs_answer" if takeover is not None else "queued"
            kind, detail = "requeued", "login required"
            state = _portal_state(session, portal)
            if state.health != "needs_login":
                push.notify("needs_login", "Login needed", needs_login_message(portal), "/")
            state.health, state.last_error = "needs_login", needs_login_message(portal)
        elif result.outcome == "applied":
            app.status, app.last_error = "applied", ""
            kind, detail = "applied", ""
            for entry_id in result.used_entry_ids:
                entry = session.get(AnswerEntry, entry_id)
                if entry is not None:
                    entry.usage_count += 1
        elif result.outcome == "needs_answer":
            app.status = "needs_answer"
            app.pending_questions = [{"text": q.text, "kind": q.kind, "options": list(q.options)}
                                     for q in result.questions]
            kind, detail = "needs_answer", result.questions[0].text if result.questions else result.reason
            # e.g. "Finished by hand, but no confirmation was seen"; never an earlier attempt's error
            app.last_error = result.reason
            if not handed:
                self._save_html(app.id, result.page_html, now)
        elif result.closed:
            app.status, app.last_error = "skipped", result.reason  # off Review's lists; never retried
            kind, detail = "skipped", result.reason
        elif result.external_url:
            kind, detail = self._hand_off(session, app, result.external_url)
        else:
            app.status, app.last_error = "failed", result.reason
            if not handed:
                app.screenshot_path = self._save_screenshot(app.id, result.screenshot, now)
                self._save_html(app.id, result.page_html, now)
            kind, detail = "failed", result.reason
        session.add(ApplicationEvent(application_id=app.id, kind=kind, source=portal, detail=detail, at=now))
        if result is not None and (result.outcome == "applied"
                                   or (result.outcome != "needs_answer" and result.external_url)):
            self._queue_mail(session, app)
        if takeover is not None:
            session.add(ApplicationEvent(application_id=app.id, kind="takeover_ended", source=portal,
                                         detail=takeover.reason or "done", at=now))
        elif kind == "applied":
            push.notify("applied", "Application sent", f"{app.job.company} - {app.job.title}", "/tracker")
        elif kind == "needs_answer" and not detail.endswith(SAVE_HINT):  # a refused password is told once
            push.notify("needs_answer", "Needs your answer" if app.pending_questions else "Needs you", f"{app.job.company} - {app.job.title}",
                        "/review?seg=needs")
        elif kind == "failed" and detail == NOT_EASY_APPLY:
            push.notify("sent_back", "Sent back to Review",
                        f"{app.job.company} - {app.job.title}: not Easy Apply, apply on the company site", "/review")

    @staticmethod
    def _queue_mail(session: Session, app: Application) -> None:
        try:
            mailer.queue_mail(session, app, "auto")
        except Exception:
            log.exception("queueing the recruiter mail for application %s failed", app.id)

    @staticmethod
    def _handoff_wanted(session: Session, app: Application, kind: str) -> bool:
        """The owner queued this job by hand, or the profile lets that robot apply on its own."""
        from .portals.linkedin.linkcheck import _queued_by

        if _queued_by(session, app.id) == "owner":
            return True
        profile = session.get(Profile, app.profile_id) if app.profile_id else None
        return profile is not None and profile.auto_apply_for(kind)

    def _hand_off(self, session: Session, app: Application, url: str) -> tuple[str, str]:
        """The job has no Easy Apply: its Apply link is where it is applied. Workday goes to the Workday
        queue; any other site becomes a company-site job for the owner. Never counted as applied."""
        from .ingest import upsert_handoff_company

        job = app.job
        job.external_url, job.external_kind = url, external_kind(url)
        if job.external_kind in HANDOFF_KINDS:
            upsert_handoff_company(session, url, job.company, job.portal)
            to = job.external_kind.capitalize()
            if job.external_kind in OFF_UNTIL_SET and not self._handoff_wanted(session, app, job.external_kind):
                # Queued automatically for Easy Apply; that robot's auto-apply is off: it waits in Review.
                app.status, app.last_error = "matched", ""
                return "routed", f"Apply link goes to {to}; {to} auto-apply is off"
            app.status, app.last_error = "queued", ""
            return "queued", f"handed off to {to}"
        app.status, app.last_error = "matched", NOT_EASY_APPLY
        return "failed", NOT_EASY_APPLY

    def _save_screenshot(self, app_id: int, png: bytes | None, now: datetime) -> str | None:
        if not png:
            return None
        path = self._screenshots_dir / f"{app_id}-{int(now.timestamp())}.png"
        try:
            self._screenshots_dir.mkdir(parents=True, exist_ok=True)
            path.write_bytes(png)
        except OSError:
            log.exception("saving the screenshot for application %s failed", app_id)
            return None
        return str(path)

    def _save_html(self, app_id: int, html: str | None, now: datetime) -> None:
        """The page's DOM next to the screenshot (same base name, .html): local debugging, pruned with it."""
        if not html:
            return
        path = self._screenshots_dir / f"{app_id}-{int(now.timestamp())}.html"
        try:
            self._screenshots_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(html, encoding="utf-8")
        except OSError:
            log.exception("saving the page HTML for application %s failed", app_id)

    # -- watchdog ----------------------------------------------------------------------------

    async def _watchdog(self) -> None:
        self.check_stuck()

    def check_stuck(self) -> list[str]:
        """Cancel the runs that hung: waiting for the portal's browser past LOCK_WAIT_LIMIT_SECONDS, or working past
        the run limit. A take-over the owner drives is never cut short. Returns the portals reset."""
        now, reset = self._monotonic(), []
        for portal, (phase, since) in list(self._phase.items()):
            limit = LOCK_WAIT_LIMIT_SECONDS if phase == "lock" else self._run_limit if phase == "work" else None
            task = self._run_tasks.get(portal)
            if limit is None or task is None or task.done() or portal in self._reset or now - since <= limit:
                continue
            log.error("apply run for %s stuck (%s) for %d s: resetting it", portal, phase, now - since)
            self._reset.add(portal)
            task.cancel()
            reset.append(portal)
        return reset

    async def _after_stuck(self, portal: str) -> None:
        """A run the watchdog cancelled: a job it was applying to may have been sent, so it is marked failed for the
        owner to check (never queued again by itself); the browser is closed and the queue starts again soon."""
        app_id = self._run_app.get(portal)
        try:
            with self._session_factory() as session:
                app = session.get(Application, app_id) if app_id is not None else None
                if app is not None and app.status == "applying":
                    now = now_utc()
                    app.status, app.last_error, app.updated_at, app.retry_at = "failed", STUCK_REASON, now, None
                    session.add(ApplicationEvent(application_id=app.id, kind="failed", source=portal,
                                                 detail=STUCK_REASON, at=now))
                    session.commit()
        except Exception:
            log.exception("marking the stuck application on %s failed", portal)
        await self._drop_browser(portal)
        push.notify("stuck", f"{portal.capitalize()} was stuck and has been reset",
                    "Its queue starts again in a minute." + (" Check the job it was applying to." if app_id else ""),
                    "/tracker" if app_id else "/")
        if not self._stopping:
            self._schedule(portal, now_utc() + timedelta(seconds=RESTART_AFTER_STUCK_SECONDS))

    async def _drop_browser(self, portal: str) -> None:
        if self._browser is None:
            return
        try:
            await asyncio.wait_for(self._browser.drop(portal), timeout=DROP_TIMEOUT_SECONDS)
        except Exception:
            log.exception("dropping the %s browser failed", portal)

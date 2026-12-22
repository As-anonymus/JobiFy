from __future__ import annotations

import asyncio
from dataclasses import replace
import logging
import random
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .browser import BrowserManager
from .companies import note_ratings
from .apify import ACTORS, ApifyAuthError, ApifyCreditError, BudgetSkip
from .duplicates import find_twin
from .ingest import absorb_invite, count_filtered, is_invite, already_stored, remember_seen, select_new_matches, store_match
from .funnel import notify_if_stuck
from .host import MACHINE
from .matching import evaluate, reject_reason
from . import misses, handoff_links, net, push
from .locks import PortalLocks
from .models import SOURCE_PORTALS, AppSettings, PortalSettings, PortalState, Profile, ScanLog
from .pacing import is_active, next_scan_delay, seconds_until_active
from .portals.base import (HANDOFF_KINDS, LINKEDIN_NEEDS_LOGIN_MESSAGE, SOURCE_LABELS, JobDetail, JobPosting, PortalAdapter, PortalError,
                           PortalNeedsLogin, supports_apply)
from .portals.text import extract_emails
from .timeutil import now_utc

log = logging.getLogger(__name__)

NEEDS_LOGIN_MESSAGE = f"Naukri login expired — log in on the {MACHINE}"


LOGIN_SITE_NAMES = {"naukri": "Naukri", "instahyre": "Instahyre", "workday": "Workday", "greenhouse": "Greenhouse"}


def needs_login_message(portal: str) -> str:
    """The sign-in warning for this job site, by its own name (it once said Naukri for every site)."""
    if portal == "linkedin":
        return LINKEDIN_NEEDS_LOGIN_MESSAGE
    name = LOGIN_SITE_NAMES.get(portal) or SOURCE_LABELS.get(portal) or portal.replace("_", " ").title()
    return f"{name} login expired — log in on the {MACHINE}"
NEEDS_TOKEN_MESSAGE = "Apify token missing or invalid"
CREDIT_MESSAGE = "Apify credit used up — sources paused until next month"
# The Apify sources keep the scan hours of the Naukri portal (one set of owner-visible hours).
HOURS_PORTAL = "naukri"
# The apply queue's circuit breaker writes "Stopped after N failures in a row: ...". Only the owner
# (Resume / "logged in") clears it; a scan, good or bad, leaves it in place.
STOPPED_PREFIX = "Stopped after"


def apply_stopped(state: PortalState) -> bool:
    """The apply queue stopped this portal (an apply error, or LinkedIn's login challenge): a scan
    must not overwrite that with its own result."""
    if state.health == "needs_login" and state.portal in SOURCE_PORTALS:
        return True
    return state.health == "error" and (state.last_error or "").startswith(STOPPED_PREFIX)


def _set_error(state: PortalState, message: str) -> None:
    if not apply_stopped(state):
        state.health, state.last_error = "error", message


async def _set_failed(state: PortalState, exc: Exception | None, message: str) -> dict:
    """A failed scan's state and result: waiting for the internet when this computer lost its connection,
    else the site's error."""
    if not await net.caused_by_drop(exc):
        _set_error(state, message)
        return {"error": message}
    if not apply_stopped(state):
        state.health, state.last_error = net.OFFLINE, net.NO_INTERNET
    return {"error": net.NO_INTERNET, "offline": True}


FIRST_SCAN_DELAY_SECONDS = 10
# Detail pages are the bulk of a scan's traffic; cap them to keep the account's
# footprint human-sized. Uncapped matches are not stored, so the next scan finds them.
MAX_DETAILS_PER_SCAN = 12
# Naukri's Recommended Jobs tabs change slowly: read them at most this often (more often only while
# a read's matches are still deferred by the detail cap).
RECO_INTERVAL = timedelta(hours=2)
# An Apify source whose last scan failed tries again after this, not its full (often daily) interval.
SOURCE_RETRY = timedelta(hours=3)
# A scan is normally a few minutes; past this, assume Chrome is hung.
SCAN_TIMEOUT_SECONDS = 25 * 60
DROP_TIMEOUT_SECONDS = 60
STOP_TIMEOUT_SECONDS = 15
# While the internet is down, look for it this often; once it is back, rescan after a short random wait.
CONNECTION_CHECK_SECONDS = 20
BACK_ONLINE_DELAY_SECONDS = (5, 30)
# A site that "lost the connection" again this soon after a rescan waits for its normal scan time.
BACK_ONLINE_GAP = timedelta(minutes=10)


async def _details(adapter: PortalAdapter, posting: JobPosting) -> JobDetail:
    """Fetch the detail page; on anything but a login wall, use the posting's own text."""
    try:
        detail = await adapter.fetch_details(posting)
    except PortalNeedsLogin:
        raise
    except Exception:
        log.warning("detail fetch for %s %s failed; using search text", adapter.name,
                    posting.portal_job_id, exc_info=True)
        return JobDetail(description=posting.description, emails=extract_emails(posting.description),
                         complete=False)
    # A Workday or Greenhouse job behind a short link or a company page: its robot's address, so it queues there.
    url = await handoff_links.canonical(detail.external_url, posting.company)
    return detail if url == detail.external_url else replace(detail, external_url=url)


def _next_month_start(now: datetime) -> datetime:
    now = now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)
    year, month = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
    return datetime(year, month, 1, tzinfo=timezone.utc)


SCAN_LOG_KEEP = timedelta(days=30)


def _hours(session: Session, portal: str) -> PortalSettings:
    key = HOURS_PORTAL if portal in SOURCE_PORTALS else portal
    return session.get(PortalSettings, key) or PortalSettings(portal=key)


def _state(session: Session, portal: str) -> PortalState:
    state = session.get(PortalState, portal)
    if state is None:
        state = PortalState(portal=portal)
        session.add(state)
    return state


async def run_scan(
    session: Session,
    adapter: PortalAdapter,
    now: datetime,
    detail_delay: Callable[[], Awaitable[None]],
    profile_delay: Callable[[], Awaitable[None]],
    handoff_can_apply: bool | dict[str, bool] = False,
) -> dict:
    """`handoff_can_apply`: per hand-off robot (a bare bool: Workday), whether it can apply, so jobs whose
    link goes to it may auto-queue."""
    can_handoff = handoff_can_apply if isinstance(handoff_can_apply, dict) else {"workday": handoff_can_apply}
    state = _state(session, adapter.name)
    app_settings = session.get(AppSettings, 1)
    if app_settings is not None and app_settings.paused:
        return {"skipped": "paused"}
    # A needs_login on an Apify source is LinkedIn's apply login: it pauses applying, not discovery.
    if state.health == "needs_login" and adapter.name not in SOURCE_PORTALS:
        return {"skipped": "needs_login"}
    if state.paused:
        return {"skipped": "source_paused"}

    profiles = session.scalars(
        select(Profile).where(Profile.archived.is_(False)).order_by(Profile.id)
    ).all()
    if not profiles:
        return {"seen": 0, "duplicate": 0, "filtered": 0, "new": 0}
    specs = [p.to_spec() for p in profiles]
    by_id = {p.id: p for p in profiles}
    spec_by_id = {s.id: s for s in specs}
    # LinkedIn jobs are applied by the apply queue's LinkedIn adapter (the scan adapter is the Apify source).
    can_apply = supports_apply(adapter) or adapter.name == "linkedin"

    inline = getattr(adapter, "details_inline", False)
    budget_skip = None
    try:
        postings = []
        for i, spec in enumerate(specs):
            if i and not inline:
                await profile_delay()
            try:
                postings.extend(await adapter.discover(spec))
            except BudgetSkip as skip:
                if not postings:
                    raise
                budget_skip = str(skip)  # keep what the earlier profiles already paid for
                break
        invites: list[JobPosting] = []
        invites_error = None
        if hasattr(adapter, "discover_invites"):
            await profile_delay()
            try:
                invites = list(await adapter.discover_invites())
            except PortalNeedsLogin:
                raise
            except Exception as e:  # the search results are still worth storing
                log.warning("invite scan of %s failed", adapter.name, exc_info=True)
                invites_error = str(e)
        reco: list[JobPosting] = []
        reco_error = None
        reco_read = hasattr(adapter, "discover_recommended") and (state.reco_next_at is None
                                                                  or state.reco_next_at <= now)
        if reco_read:
            await profile_delay()
            try:
                reco = list(await adapter.discover_recommended())
            except PortalNeedsLogin:
                raise
            except Exception as e:  # the search results are still worth storing
                log.warning("recommended-jobs read of %s failed", adapter.name, exc_info=True)
                reco_error = str(e) or type(e).__name__
        # Invites first, so the detail cap never starves them; recommendations last, so a job that
        # search also found keeps "search" as its source.
        candidates, stats = select_new_matches(session, invites + postings + reco, specs, now)
        note_ratings(session, invites + postings + reco, now)  # free: the portal sent them with the jobs
        if invites_error is not None:
            stats["invites_error"] = invites_error
        if reco_read:
            stats["reco_seen"] = len(reco)
        if reco_error is not None:
            stats["reco_error"] = reco_error
        if budget_skip is not None:
            stats["skipped"] = budget_skip
        cap = len(candidates) if inline else MAX_DETAILS_PER_SCAN  # inline details cost no page loads
        stats["deferred"] = max(0, len(candidates) - cap)
        reco_deferred = any(c.posting.found_via.startswith("reco_") for c in candidates[cap:])
        candidates = candidates[:cap]
        stats["new"] = len(candidates)
        for c in candidates:
            if not inline:
                await detail_delay()
            detail = await _details(adapter, c.posting)
            twin = await find_twin(session, c.posting.portal, c.posting.company, c.posting.title,
                                   detail.description or c.posting.description, now)
            # No await between this check and store_match: another portal's scan cannot interleave.
            reason = already_stored(session, c.posting, detail, now)
            if reason and is_invite(c.posting):
                # Marked when a stored job can take it; otherwise remembered so it isn't refetched.
                absorbed = absorb_invite(session, c.posting, now, detail)
                stats["duplicate"] += 1
                stats["new"] -= 1
                if absorbed:
                    stats["invites_marked"] = stats.get("invites_marked", 0) + 1
                if not absorbed or reason != "already stored":
                    # Nothing markable, or only the detail (Workday URL) tied it to the stored job:
                    # a later scan could not recognise it before fetching, so remember it.
                    remember_seen(session, c.posting, reason, now)
                continue
            if reason:
                remember_seen(session, c.posting, reason, now)
                stats["duplicate"] += 1
                stats["new"] -= 1
                continue
            if c.rescore:
                if not detail.complete:  # no text to score yet: try again next scan
                    stats["new"] -= 1
                    stats["deferred"] += 1
                    continue
                full = replace(c.posting, description=detail.description)
                m = evaluate(full, spec_by_id[c.profile_id], now)
                if m is None:
                    remember_seen(session, c.posting, "filtered", now)
                    stats["new"] -= 1
                    count_filtered(stats, reject_reason(full, spec_by_id[c.profile_id], now) or "keywords")
                    misses.record(session, full, specs, now, title_only=False)
                    continue
                c = replace(c, match=m)
            profile = by_id[c.profile_id]
            # The same job already acted on from another site: never auto-applied, it waits in Review.
            app = store_match(session, c, detail, now,
                              auto_apply=twin is None and can_apply and profile.auto_apply_for(adapter.name),
                              handoff_auto_apply={k: twin is None and bool(can_handoff.get(k)) and profile.auto_apply_for(k)
                                                  for k in HANDOFF_KINDS})
            if twin is not None:
                app.job.duplicate_of_id = twin.id
                session.commit()
                stats["twins"] = stats.get("twins", 0) + 1
        if hasattr(adapter, "sweep_closed"):
            try:
                closed = await adapter.sweep_closed(session, now)
            except Exception:  # a bad check never costs the scan its matches
                log.warning("closed-job check of %s failed", adapter.name, exc_info=True)
                session.rollback()
                closed = 0
            if closed:
                stats["closed"] = closed
        if hasattr(adapter, "read_applies") and adapter.applies_due(now):
            from .portals.naukri.applies import note_recruiter_actions

            if not inline:
                await profile_delay()
            try:
                actions = await adapter.read_applies(now)
            except PortalNeedsLogin:
                raise
            except Exception as e:  # the scan's matches are already stored
                log.warning("applies read of %s failed", adapter.name, exc_info=True)
                stats["applies_error"] = str(e) or type(e).__name__
                actions = None
            if actions:
                noted = note_recruiter_actions(session, actions, now)
                if noted:
                    stats["recruiter_actions"] = noted
        if hasattr(adapter, "read_inbox") and adapter.inbox_due(now):
            from .portal_inbox import known_conv_keys, store_messages

            if not inline:
                await profile_delay()
            try:
                messages = await adapter.read_inbox(now, known_conv_keys(session, adapter.name))
            except PortalNeedsLogin:
                raise
            except Exception as e:  # the scan's matches are already stored
                log.warning("inbox read of %s failed", adapter.name, exc_info=True)
                stats["inbox_error"] = str(e) or type(e).__name__
                messages = None
            if messages:
                added = store_messages(session, adapter.name, messages, now)
                if added:
                    stats["messages"] = added
    except PortalNeedsLogin:
        session.rollback()
        if state.health != "needs_login":
            push.notify("needs_login", "Login needed", needs_login_message(adapter.name), "/")
        state.health, state.last_error = "needs_login", needs_login_message(adapter.name)
        session.commit()
        return {"error": "needs_login"}
    except BudgetSkip as skip:
        session.rollback()
        state.last_stats = {"skipped": str(skip)}  # not an error: health stays as it was
        session.commit()
        return {"skipped": str(skip)}
    except ApifyAuthError:
        session.rollback()
        if not apply_stopped(state):  # an apply-side needs_login keeps priority until the owner clears it
            state.health, state.last_error = "needs_token", NEEDS_TOKEN_MESSAGE
        session.commit()
        return {"error": "needs_token"}
    except ApifyCreditError:
        session.rollback()
        if not apply_stopped(state):
            state.health, state.last_error = "error", CREDIT_MESSAGE
        state.next_scan_at = _next_month_start(now)
        session.commit()
        return {"error": CREDIT_MESSAGE}
    except PortalError as e:
        session.rollback()
        result = await _set_failed(state, e, str(e))
        session.commit()
        return result
    except Exception as e:  # keep the scheduler alive
        log.exception("scan of %s failed", adapter.name)
        session.rollback()
        message = str(e) or type(e).__name__  # transport errors can have an empty message
        result = await _set_failed(state, e, message)
        session.commit()
        return result

    if reco_read:
        # Recommended matches left over by the detail cap: read again next scan (they were not stored).
        # Search leftovers alone, or a failed read, wait the full interval, so the page is not reloaded every scan.
        state.reco_next_at = None if reco_error is None and reco_deferred else now + RECO_INTERVAL
    state.last_scan_at = now
    state.last_stats = stats
    if not apply_stopped(state):
        state.health, state.last_error = "ok", ""
    if "skipped" not in stats:  # a budget-skipped run scanned nothing: no log
        session.add(ScanLog(portal=adapter.name, at=now, stats=dict(stats)))
        session.execute(delete(ScanLog).where(ScanLog.at < now - SCAN_LOG_KEEP))
        session.flush()
        notify_if_stuck(session, state, now, SOURCE_LABELS.get(adapter.name, adapter.name.capitalize()))
    session.commit()
    return stats


class ScanScheduler:
    def __init__(
        self,
        session_factory: Callable[[], Session],
        adapters: dict[str, PortalAdapter],
        rng: random.Random | None = None,
        browser: BrowserManager | None = None,
        scan_timeout: float = SCAN_TIMEOUT_SECONDS,
        locks: PortalLocks | None = None,
        after_scan: Callable[[str], None] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._adapters = adapters
        self._rng = rng or random.Random()
        self._browser = browser
        self._scan_timeout = scan_timeout
        self._locks = locks or PortalLocks()
        # Called with the portal after each scan, so jobs the scan auto-queued get applied.
        self._after_scan = after_scan
        self._scheduler = AsyncIOScheduler(
            job_defaults={"misfire_grace_time": None, "coalesce": True}
        )
        self._running: set[str] = set()
        self._scanning: set[str] = set()
        self._tasks: set[asyncio.Task] = set()
        self._current: dict[str, asyncio.Task] = {}  # portal -> its running scan
        self._halted: set[str] = set()  # scans stopped by a pause
        self._stopping = False
        self._net_watch: asyncio.Task | None = None
        self._back_online_at: dict[str, datetime] = {}

    def start(self) -> None:
        self._scheduler.start()
        with self._session_factory() as session:
            if session.scalar(select(PortalState.portal).where(PortalState.health == net.OFFLINE).limit(1)):
                self.watch_connection()  # it was down when the app stopped
        first = now_utc() + timedelta(seconds=FIRST_SCAN_DELAY_SECONDS)
        for portal in self._adapters:
            self._schedule(portal, self._first_run(portal, first))

    def _first_run(self, portal: str, first: datetime) -> datetime:
        """Paid sources do not rescan on every app restart: they wait out their interval."""
        if portal not in SOURCE_PORTALS:
            return first
        try:
            with self._session_factory() as session:
                state = session.get(PortalState, portal)
                times = [] if state is None else [state.next_scan_at, state.last_scan_at and
                                                  state.last_scan_at + ACTORS[portal].interval]
        except Exception:
            log.exception("reading the %s schedule failed", portal)
            return first
        times = [t if t.tzinfo else t.replace(tzinfo=timezone.utc) for t in times if t is not None]
        return max([first, *times])

    def shutdown(self) -> None:
        if self._scheduler.running:
            self._scheduler.shutdown(wait=False)

    async def stop(self) -> None:
        """Stop scheduling and cancel any in-flight scan before the browser closes."""
        self._stopping = True
        self.shutdown()
        tasks = [t for t in (*self._tasks, self._net_watch) if t is not None and not t.done()]
        for t in tasks:
            t.cancel()
        # Bounded: asyncio.wait returns after the timeout even if a task swallows its cancellation
        # (wait_for around a gather would wait for the cancelled gather to finish).
        if tasks:
            _, pending = await asyncio.wait(tasks, timeout=STOP_TIMEOUT_SECONDS)
            if pending:
                log.error("scans did not stop within %s s", STOP_TIMEOUT_SECONDS)

    def halt(self, portal: str | None = None) -> None:
        """Stop the running scan of `portal` (all portals when None) at once, because it was paused. Jobs the
        scan had not stored yet are dropped; the next scan after Resume finds them again."""
        for name, task in list(self._current.items()):
            if (portal is None or name == portal) and name in self._scanning and not task.done():
                self._halted.add(name)
                task.cancel()

    def watch_connection(self) -> None:
        """The internet is down: look for it until it is back, then let the waiting sites go on."""
        if self._stopping or (self._net_watch is not None and not self._net_watch.done()):
            return
        self._net_watch = asyncio.get_running_loop().create_task(self._until_online())

    async def _until_online(self) -> None:
        while True:
            await asyncio.sleep(CONNECTION_CHECK_SECONDS)
            try:
                if await net.online():
                    self._back_online()
                    return
            except Exception:
                log.exception("checking the internet connection failed")

    def _back_online(self) -> None:
        """Clear "No internet" everywhere, rescan the browser sites soon and kick the apply queues. Paid sources
        keep their schedule."""
        with self._session_factory() as session:
            waiting = session.scalars(select(PortalState).where(PortalState.health == net.OFFLINE)).all()
            names = [s.portal for s in waiting]
            for state in waiting:
                state.health, state.last_error = "ok", ""
            session.commit()
        log.info("internet is back: %s", ", ".join(names) or "nothing was waiting")
        now = now_utc()
        for portal in names:
            if self._after_scan is not None and (portal not in SOURCE_PORTALS or portal == "linkedin"):
                try:
                    self._after_scan(portal)
                except Exception:
                    log.exception("kicking the %s applies failed", portal)
            last = self._back_online_at.get(portal)
            if (portal in SOURCE_PORTALS or portal not in self._adapters or portal in self._running
                    or (last is not None and now - last < BACK_ONLINE_GAP)):
                continue
            self._back_online_at[portal] = now
            self._schedule(portal, now + timedelta(seconds=self._rng.uniform(*BACK_ONLINE_DELAY_SECONDS)))

    def is_scanning(self, portal: str) -> bool:
        """True while a scan holds the portal (not while it waits for an apply to finish)."""
        return portal in self._scanning

    def scan_now(self, portal: str) -> str:
        """Queue an immediate scan: "started", or why not ("running", "paused", "needs_login", "inactive")."""
        if portal in self._running:
            return "running"
        with self._session_factory() as session:
            app_settings = session.get(AppSettings, 1)
            if app_settings is not None and app_settings.paused:
                return "paused"
            state = session.get(PortalState, portal)
            if state is not None and state.paused:
                return "paused"
            if state is not None and state.health == "needs_login" and portal not in SOURCE_PORTALS:
                return "needs_login"
            if not is_active(_hours(session, portal), now_utc()):
                return "inactive"
        self._schedule(portal, now_utc())
        return "started"

    def _schedule(self, portal: str, run_at: datetime) -> None:
        self._scheduler.add_job(
            self._run, "date", run_date=run_at, args=[portal], id=portal, replace_existing=True
        )

    async def _detail_delay(self) -> None:
        await asyncio.sleep(self._rng.uniform(3, 8))

    async def _profile_delay(self) -> None:
        await asyncio.sleep(self._rng.uniform(20, 60))

    async def _run(self, portal: str) -> None:
        if self._stopping or portal in self._running:
            return
        self._running.add(portal)
        task = asyncio.current_task()
        self._tasks.add(task)
        self._current[portal] = task
        session = None
        scanned = dropped = False
        try:
            # The apply queue drives the same browser; wait for it outside the scan timeout.
            async with self._locks.get(portal):
                self._scanning.add(portal)
                try:
                    session = self._session_factory()
                    source = session.get(PortalState, portal)
                    if not (source and source.paused) and is_active(_hours(session, portal), now_utc()):
                        scanned = True
                        result = await asyncio.wait_for(
                            run_scan(session, self._adapters[portal], now_utc(),
                                     self._detail_delay, self._profile_delay,
                                     handoff_can_apply={k: supports_apply(self._adapters.get(k))
                                                        for k in HANDOFF_KINDS}),
                            timeout=self._scan_timeout,
                        )
                        dropped = bool(result.get("offline"))
                except asyncio.CancelledError:
                    if portal not in self._halted:
                        raise  # shutdown
                    self._halted.discard(portal)
                    task.uncancel()
                    log.info("scan of %s stopped: paused", portal)
                    if session is not None:
                        session.rollback()
                except TimeoutError:
                    log.error("scan of %s timed out after %ss", portal, self._scan_timeout)
                    dropped = await self._recover_from_hang(session, portal)
                except Exception:
                    log.exception("scan of %s crashed", portal)
                    if session is not None:
                        session.rollback()
                finally:
                    self._scanning.discard(portal)
            if scanned and self._after_scan is not None:
                if portal not in SOURCE_PORTALS or portal == "linkedin":  # other sources have no apply queue
                    try:
                        self._after_scan(portal)
                    except Exception:
                        log.exception("after-scan hook for %s failed", portal)
                for kind in HANDOFF_KINDS:
                    if portal != kind and kind in self._adapters:
                        try:  # a scan can queue jobs handed off to Workday / Greenhouse
                            self._after_scan(kind)
                        except Exception:
                            log.exception("after-scan hook for %s failed", kind)
            try:
                self._reschedule(session, portal)
            except Exception:
                log.exception("rescheduling %s failed; using default delay", portal)
                self._schedule(portal, now_utc() + timedelta(seconds=self._rng.uniform(15 * 60, 25 * 60)))
            if dropped:  # after rescheduling, so the rescan on reconnecting is not overwritten
                self.watch_connection()
        finally:
            self._running.discard(portal)
            self._tasks.discard(task)
            if self._current.get(portal) is task:
                del self._current[portal]
            if session is not None:
                session.close()

    async def _recover_from_hang(self, session: Session | None, portal: str) -> bool:
        """Record the hang and restart that Chrome; True when the lost internet connection caused it."""
        dropped = False
        if session is not None:
            try:
                session.rollback()
                state = _state(session, portal)
                result = await _set_failed(
                    state, None, f"Scan timed out after {round(self._scan_timeout / 60)} min; restarting Chrome")
                dropped = bool(result.get("offline"))
                session.commit()
            except Exception:
                log.exception("recording the %s timeout failed", portal)
                session.rollback()
        if self._browser is not None:
            try:
                await asyncio.wait_for(self._browser.drop(portal), timeout=DROP_TIMEOUT_SECONDS)
            except Exception:
                log.exception("dropping the %s browser failed", portal)
        return dropped

    def _reschedule(self, session: Session | None, portal: str) -> None:
        if session is None:
            raise RuntimeError("no database session")
        ps = _hours(session, portal)
        now = now_utc()
        if portal in SOURCE_PORTALS:
            state = _state(session, portal)
            paused = state.next_scan_at
            credit = state.health == "error" and state.last_error == CREDIT_MESSAGE
            if (credit or apply_stopped(state)) and paused is not None:
                paused = paused if paused.tzinfo else paused.replace(tzinfo=timezone.utc)
                if paused > now:  # out of credit: nothing to do before the month turns
                    self._schedule(portal, paused)
                    return
            delay = ACTORS[portal].interval.total_seconds()
            if state.health in ("error", net.OFFLINE) and not credit and not apply_stopped(state):
                # a failed run (often one network blip) tries again sooner; the budget still caps spend
                delay = min(delay, SOURCE_RETRY.total_seconds())
        else:
            delay = next_scan_delay(ps, self._rng) if is_active(ps, now) else 0.0
        if is_active(ps, now) or portal in SOURCE_PORTALS:
            # the run must land inside the active hours: otherwise it moves to the next window start
            if not is_active(ps, now + timedelta(seconds=delay)):
                delay += seconds_until_active(ps, now + timedelta(seconds=delay), self._rng)
        else:
            delay = seconds_until_active(ps, now, self._rng)
        next_at = now + timedelta(seconds=delay)
        _state(session, portal).next_scan_at = next_at
        session.commit()
        self._schedule(portal, next_at)

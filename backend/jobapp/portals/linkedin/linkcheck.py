"""Daily LinkedIn Apply-link check: open a matched job's LinkedIn page (no Easy Apply) and read where its
Apply button leads. A Workday link puts the company on the Workday scan list and routes the job to the
Workday queue; any other link makes it a company-site job. It shares the LinkedIn portal lock and browser
with Easy Apply, so the two never run at the same time. Never solves or works around a checkpoint: that
stops the check and sets LinkedIn `needs_login`, like Easy Apply."""
from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Callable
from datetime import datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from jobapp import links
from jobapp.browser import BrowserManager, open_page
from jobapp.locks import PortalLocks
from jobapp.models import (AppSettings, Application, ApplicationEvent, Job, PortalSettings, PortalState, Profile,
                           ScanLog)
from jobapp.pacing import is_active
from jobapp.portals.closed import CLOSED_REASON, page_says_closed
from jobapp.portals.base import (HANDOFF_KINDS, LINKEDIN_NEEDS_LOGIN_MESSAGE, PortalNeedsLogin, external_kind, is_linkedin_url)
from jobapp.portals.linkedin.easy_apply import (EASY_APPLY, EXTERNAL_APPLY, PAGE_MS, raise_if_challenge,
                                                unwrap_link)
from jobapp.timeutil import local_day_bounds, now_utc

log = logging.getLogger(__name__)

PORTAL = "linkedin"
LOG_PORTAL = "linkedin_links"
NOT_EASY_APPLY = "Not Easy Apply — apply on the company site"
INTERVAL = timedelta(hours=1)
FIRST_RUN_SECONDS = 60
GAP_SECONDS = (30, 90)
GOTO_TIMEOUT_MS = 30_000
PAGE_DEADLINE_SECONDS = 120
CLOSE_TIMEOUT_SECONDS = 10
STOP_TIMEOUT_SECONDS = 15


async def read_apply_link(page: Page) -> tuple[str, str | None]:
    """("easy", None), ("external", unwrapped link), ("closed", None) or ("none", None) for an opened job page. Raises
    PortalNeedsLogin on a checkpoint, authwall, login page or CAPTCHA."""
    await raise_if_challenge(page)
    try:
        await page.locator(f"{EASY_APPLY}, {EXTERNAL_APPLY}").first.wait_for(state="attached", timeout=PAGE_MS)
    except PlaywrightError:
        pass  # decided below: a challenge, or no Apply button at all
    if await page.locator(EASY_APPLY).count():
        return "easy", None
    await raise_if_challenge(page, check_text=True)
    link = page.locator(EXTERNAL_APPLY).first
    href = await link.get_attribute("href") if await link.count() else None
    if href:
        return "external", unwrap_link(href)
    if await page_says_closed(page):
        return "closed", None
    return "none", None


def _blocked(session: Session, now: datetime) -> str | None:
    """Why the check must not run now: the app or LinkedIn is paused, LinkedIn needs the owner, or it is
    outside LinkedIn's active hours."""
    app_settings = session.get(AppSettings, 1)
    if app_settings is not None and app_settings.paused:
        return "paused"
    state = session.get(PortalState, PORTAL)
    if state is not None and (state.paused or state.health != "ok"):
        return "paused" if state.paused else state.health
    if not is_active(session.get(PortalSettings, PORTAL) or PortalSettings(portal=PORTAL), now):
        return "outside_hours"
    return None


def checked_today(session: Session, now: datetime) -> int:
    start, end = local_day_bounds(now)
    return session.scalar(select(func.count()).select_from(Job)
                          .where(Job.link_checked_at >= start, Job.link_checked_at < end))


def pending_application_ids(session: Session, limit: int) -> list[int]:
    """Matched or queued LinkedIn applications not checked yet whose job still links to linkedin.com,
    newest job first."""
    rows = session.execute(
        select(Application.id, Job.external_url).join(Job, Job.id == Application.job_id)
        .where(Job.portal == PORTAL, Job.link_checked_at.is_(None), Application.status.in_(("matched", "queued")),
               Job.external_kind.is_(None) | (Job.external_kind == "other"))
        .order_by(Job.first_seen_at.desc(), Application.id.desc())).all()
    return [app_id for app_id, url in rows if is_linkedin_url(url)][:limit]


class LinkChecker:
    def __init__(self, session_factory: Callable[[], Session], browser: BrowserManager, locks: PortalLocks,
                 rng: random.Random | None = None, *, on_handoff: Callable[[str], None] | None = None,
                 sleep=asyncio.sleep) -> None:
        self._session_factory = session_factory
        self._browser = browser
        self._locks = locks
        self._rng = rng or random.Random()
        self._on_handoff = on_handoff
        self._sleep = sleep
        self._scheduler = AsyncIOScheduler(job_defaults={"misfire_grace_time": None, "coalesce": True})
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        self._scheduler.add_job(self.run_once, "interval", seconds=INTERVAL.total_seconds(), id="linkcheck",
                                next_run_time=now_utc() + timedelta(seconds=FIRST_RUN_SECONDS))
        self._scheduler.start()

    async def stop(self) -> None:
        if self._scheduler.running:
            self._scheduler.shutdown(wait=False)
        task = self._task
        if task is not None and not task.done():
            task.cancel()
            await asyncio.wait([task], timeout=STOP_TIMEOUT_SECONDS)

    async def run_once(self) -> dict | None:
        """One hourly pass; returns its stats, or None when it did not run (blocked, nothing to check, or
        a pass already in flight)."""
        if self._task is not None and not self._task.done():
            return None
        self._task = asyncio.current_task()
        try:
            return await self._run()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("LinkedIn Apply-link check crashed")
            return None
        finally:
            self._task = None

    async def _run(self) -> dict | None:
        now = now_utc()
        with self._session_factory() as session:
            if _blocked(session, now) is not None:
                return None
            ps = session.get(PortalSettings, PORTAL) or PortalSettings(portal=PORTAL)
            remaining = ps.linkcheck_daily_cap - checked_today(session, now)
            ids = pending_application_ids(session, remaining) if remaining > 0 else []
        if not ids:
            return None
        stats = {"checked": 0, "workday": 0, "easy": 0, "other": 0}
        try:
            for i, app_id in enumerate(ids):
                if i:
                    await self._sleep(self._rng.uniform(*GAP_SECONDS))
                async with self._locks.get(PORTAL):
                    with self._session_factory() as session:
                        if _blocked(session, now_utc()) is not None:
                            break  # paused, logged out or past the active hours while waiting
                    await self._check(app_id, stats)
        except PortalNeedsLogin:
            with self._session_factory() as session:
                state = session.get(PortalState, PORTAL)
                if state is None:
                    state = PortalState(portal=PORTAL)
                    session.add(state)
                state.health, state.last_error = "needs_login", LINKEDIN_NEEDS_LOGIN_MESSAGE
                session.commit()
            stats["stopped"] = "needs_login"
        finally:
            self._write_log(stats)
        return stats

    def _write_log(self, stats: dict) -> None:
        if not stats["checked"] and "stopped" not in stats:
            return
        with self._session_factory() as session:
            session.add(ScanLog(portal=LOG_PORTAL, at=now_utc(), stats=stats))
            session.commit()

    async def _check(self, app_id: int, stats: dict) -> None:
        with self._session_factory() as session:
            app = session.get(Application, app_id)
            job = app.job
            if app.status not in ("matched", "queued") or job.link_checked_at is not None:
                return
            url = job.external_url if is_linkedin_url(job.external_url) else job.url
        try:
            kind, link = await self._open_and_read(url)
            if kind == "external" and links.needs_resolving(link):  # e.g. an ad.doubleclick.net redirect
                link = await links.resolve(link) or link
        except PortalNeedsLogin:
            raise
        except (PlaywrightError, TimeoutError) as e:
            log.warning("link check of application %s failed: %s", app_id, e)
            kind, link = "failed", None
        with self._session_factory() as session:
            self._apply_result(session, session.get(Application, app_id), kind, link, stats)
            session.commit()
        if kind == "external" and external_kind(link) in HANDOFF_KINDS and self._on_handoff is not None:
            self._on_handoff(external_kind(link))

    async def _open_and_read(self, url: str) -> tuple[str, str | None]:
        ctx = await self._browser.context(PORTAL)
        page = await open_page(ctx)
        try:
            async with asyncio.timeout(PAGE_DEADLINE_SECONDS):
                await page.goto(url, wait_until="domcontentloaded", timeout=GOTO_TIMEOUT_MS)
                return await read_apply_link(page)
        finally:
            try:
                await asyncio.wait_for(page.close(), timeout=CLOSE_TIMEOUT_SECONDS)
            except (PlaywrightError, TimeoutError):
                pass

    @staticmethod
    def _apply_result(session: Session, app: Application, kind: str, link: str | None, stats: dict) -> None:
        from jobapp.ingest import upsert_handoff_company

        now = now_utc()
        job = app.job
        job.link_checked_at = now
        stats["checked"] += 1
        if kind == "easy":
            stats["easy"] += 1
        elif kind == "closed":
            stats["closed"] = stats.get("closed", 0) + 1
            if app.status in ("matched", "queued"):
                app.status, app.last_error, app.updated_at = "skipped", CLOSED_REASON, now
                session.add(ApplicationEvent(application_id=app.id, kind="skipped", source="linkedin_links",
                                             detail=CLOSED_REASON, at=now))
        elif kind in ("none", "failed") or is_linkedin_url(link):
            stats["failed"] = stats.get("failed", 0) + 1  # unreadable page: left as is, not retried today
        elif (handoff := external_kind(link)) in HANDOFF_KINDS:
            to = handoff.capitalize()
            stats[handoff] = stats.get(handoff, 0) + 1
            job.external_url, job.external_kind = link, handoff
            upsert_handoff_company(session, link, job.company, "linkedin")
            profile = session.get(Profile, app.profile_id) if app.profile_id else None
            handoff_auto = profile is not None and profile.auto_apply_for(handoff)
            if app.status == "matched" and handoff_auto:
                app.status, app.updated_at = "queued", now
                session.add(ApplicationEvent(application_id=app.id, kind="queued", source="auto",
                                             detail=f"Apply link goes to {to}", at=now))
            elif app.status == "queued" and not handoff_auto and _queued_by(session, app.id) != "owner":
                # queued automatically for Easy Apply; that robot's auto-apply is off, so it waits in Review
                app.status, app.updated_at = "matched", now
                session.add(ApplicationEvent(application_id=app.id, kind="routed", source="linkedin_links",
                                             detail=f"Apply link goes to {to}; {to} auto-apply is off", at=now))
        else:
            stats["other"] += 1
            job.external_url, job.external_kind = link, "other"
            if app.status == "queued":  # no Easy Apply to run: back to Review as a company-site job
                app.status, app.updated_at = "matched", now
                session.add(ApplicationEvent(application_id=app.id, kind="failed", source="linkedin_links",
                                             detail=NOT_EASY_APPLY, at=now))
            app.last_error = NOT_EASY_APPLY


def _queued_by(session: Session, app_id: int) -> str | None:
    """Source of the application's latest "queued" event: "owner" when the owner queued it by hand."""
    return session.scalar(select(ApplicationEvent.source)
                          .where(ApplicationEvent.application_id == app_id, ApplicationEvent.kind == "queued")
                          .order_by(ApplicationEvent.id.desc()).limit(1))

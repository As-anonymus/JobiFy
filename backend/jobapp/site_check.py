"""Closed jobs on company sites: the job's own public page is read now and then, and a job the employer has
taken down leaves Review for Skipped. One plain GET, no cookies, no login. Careful on purpose: a page that
refuses, breaks or cannot be read says nothing, and a missing page (404) counts only when seen twice."""
from __future__ import annotations

import asyncio
import html
import ipaddress
import logging
import random
import re
from collections.abc import Callable
from datetime import datetime, timedelta
from urllib.parse import urlsplit

import httpx
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from . import net
from .effort import HAND_HOSTS, on_host
from .models import Application, AppSettings, Job, SiteCheck
from .portals.closed import CLOSED_RE, close_application
from .timeutil import now_utc

log = logging.getLogger(__name__)

EVERY = timedelta(hours=1)
FIRST_RUN_SECONDS = 180
PER_RUN = 25
RECHECK = timedelta(days=3)
RECHECK_MISSING = timedelta(hours=24)
GAP_SECONDS = (2.0, 5.0)
TIMEOUT_SECONDS = 20.0
MAX_BYTES = 3_000_000
STOP_TIMEOUT_SECONDS = 10
# Signed-in portals and sites the robots already check themselves, or that turn plain readers away.
SKIP_HOSTS = (*HAND_HOSTS, "naukri.com", "indeed.com", "instahyre.com", "myworkdayjobs.com", "myworkdaysite.com",
              "google.com", "forms.gle")
_HIDDEN = re.compile(r"<(script|style|noscript|template|svg|head)\b.*?</\1\s*>|<!--.*?-->", re.I | re.S)
_TAG = re.compile(r"<[^>]+>")
_APPLY = re.compile(r"\bapply\s+(?:now|for|here|online|to this)\b|\bsubmit application\b|\bi'm interested\b", re.I)


class _Refused(Exception):
    pass


def public(url: str | None) -> bool:
    """An http(s) address on the internet, never this computer or the home network."""
    try:
        parts = urlsplit(url or "")
        host = (parts.hostname or "").lower()
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or "." not in host or host.endswith((".local", ".localhost", ".internal")):
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return True


async def _guard(request: httpx.Request) -> None:
    if not public(str(request.url)):
        raise _Refused(request.url.host)


def visible_text(page: str) -> str:
    return " ".join(html.unescape(_TAG.sub(" ", _HIDDEN.sub(" ", page))).split())


def verdict(status: int, page: str) -> str:
    """"closed" | "missing" | "open" (or cannot tell)."""
    if status in (404, 410):
        return "missing"
    if status != 200:
        return "open"
    text = visible_text(page)
    return "closed" if CLOSED_RE.search(text) and not _APPLY.search(text) else "open"


def due(session: Session, now: datetime, limit: int) -> list[int]:
    """Waiting company-site jobs to look at, never-checked and longest-unchecked first."""
    rows = session.execute(
        select(Application.id, Job.external_url)
        .join(Job, Application.job_id == Job.id).outerjoin(SiteCheck, SiteCheck.job_id == Job.id)
        .where(Application.status == "matched", Job.external_kind == "other", Job.external_url.is_not(None),
               or_(SiteCheck.job_id.is_(None),
                   (SiteCheck.closed_at.is_(None)) & (
                       (SiteCheck.checked_at < now - RECHECK)
                       | ((SiteCheck.missing > 0) & (SiteCheck.checked_at < now - RECHECK_MISSING)))))
        .order_by(SiteCheck.checked_at.is_not(None), SiteCheck.checked_at, Application.created_at))
    return [i for i, url in rows if public(url) and not on_host(url, SKIP_HOSTS)][:limit]


async def read(http: httpx.AsyncClient, url: str) -> tuple[int, str]:
    async with http.stream("GET", url) as r:
        body = bytearray()
        async for chunk in r.aiter_bytes():
            body += chunk
            if len(body) > MAX_BYTES:
                break
        return r.status_code, bytes(body).decode(r.encoding or "utf-8", "replace")


class SiteChecker:
    def __init__(self, session_factory: Callable[[], Session], *, http: httpx.AsyncClient | None = None,
                 sleep=asyncio.sleep, rng: random.Random | None = None) -> None:
        self._session_factory = session_factory
        self._http = http
        self._sleep = sleep
        self._rng = rng or random.Random()
        self._scheduler = AsyncIOScheduler(job_defaults={"misfire_grace_time": None, "coalesce": True})
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        self._scheduler.add_job(self.run_once, "interval", seconds=EVERY.total_seconds(), id="sitecheck",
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
        """One pass; its counts, or None when there was nothing to do (or the app is paused)."""
        if self._task is not None and not self._task.done():
            return None
        self._task = asyncio.current_task()
        try:
            return await self._run()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("closed-job check crashed")
            return None
        finally:
            self._task = None

    async def _run(self) -> dict | None:
        with self._session_factory() as session:
            settings = session.get(AppSettings, 1)
            if settings is not None and settings.paused:
                return None
            ids = due(session, now_utc(), PER_RUN)
        if not ids:
            return None
        stats = {"checked": 0, "closed": 0}
        http = self._http or httpx.AsyncClient(timeout=TIMEOUT_SECONDS, follow_redirects=True, max_redirects=8)
        http.event_hooks = {**http.event_hooks, "request": [_guard]}
        try:
            for i, app_id in enumerate(ids):
                if i:
                    await self._sleep(self._rng.uniform(*GAP_SECONDS))
                if not await self._check(http, app_id, stats):
                    break
        finally:
            if self._http is None:
                await http.aclose()
        log.info("closed-job check: %d read, %d closed", stats["checked"], stats["closed"])
        return stats

    async def _check(self, http: httpx.AsyncClient, app_id: int, stats: dict) -> bool:
        """False: no internet, so the rest of the pass is left for later."""
        with self._session_factory() as session:
            app = session.get(Application, app_id)
            url = app.job.external_url if app is not None and app.status == "matched" else None
        if url is None:
            return True
        try:
            found = verdict(*await read(http, url))
        except (httpx.HTTPError, httpx.InvalidURL, _Refused, LookupError) as e:
            if isinstance(e, httpx.HTTPError) and await net.caused_by_drop(e):
                return False
            found = "open"
        now = now_utc()
        with self._session_factory() as session:
            app = session.get(Application, app_id)
            if app is None or app.status != "matched" or app.job.external_url != url:
                return True  # acted on meanwhile
            row = session.get(SiteCheck, app.job_id)
            if row is None:
                row = SiteCheck(job_id=app.job_id, missing=0)
                session.add(row)
            row.checked_at = now
            row.missing = row.missing + 1 if found == "missing" else 0
            stats["checked"] += 1
            if found == "closed" or row.missing >= 2:
                row.closed_at = now
                close_application(session, app, now, "site check")
                stats["closed"] += 1
            session.commit()
        return True

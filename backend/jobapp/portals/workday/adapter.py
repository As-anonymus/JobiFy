from __future__ import annotations

import asyncio
import logging
import random
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Awaitable, Callable, Protocol
from urllib.parse import quote, urlparse

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeout
from sqlalchemy import select

from jobapp.browser import BrowserManager
from jobapp.matching import ProfileSpec
from jobapp.models import WorkdayCompany
from jobapp.portals.base import JobDetail, JobPosting, PortalError
from jobapp.portals.workday.parse import parse_detail, parse_jobs
from jobapp.timeutil import now_utc

log = logging.getLogger(__name__)

TIMEOUT_MS = 25_000
GAP_SECONDS = (60, 180)
CACHE_TTL = timedelta(minutes=10)
BACKOFF_BASE = timedelta(minutes=30)
BACKOFF_MAX = timedelta(hours=6)


@dataclass(frozen=True)
class Captured:
    status: int
    body: dict | None


class PageSource(Protocol):
    async def capture(self, url: str, *, path: str, method: str) -> Captured:
        """Load `url`; return the JSON response whose URL path is exactly `path` (or starts with it
        when `path` ends in '/') and whose method matches. body is None when none arrived in time."""
        ...


class CompanyFailure(Exception):
    pass


def _matches(response_url: str, request_method: str, path: str, method: str) -> bool:
    if request_method.upper() != method:
        return False
    p = urlparse(response_url).path
    return p.startswith(path) if path.endswith("/") else p == path


class BrowserPageSource:
    def __init__(self, browser: BrowserManager) -> None:
        self._browser = browser

    async def capture(self, url: str, *, path: str, method: str) -> Captured:
        ctx = await self._browser.context("workday")
        page = await ctx.new_page()
        try:
            try:
                async with page.expect_response(
                    lambda r: _matches(r.url, r.request.method, path, method), timeout=TIMEOUT_MS
                ) as info:
                    await page.goto(url, wait_until="domcontentloaded")
                response = await info.value
                try:
                    body = await response.json()
                except Exception:
                    body = None
                return Captured(response.status, body)
            except PlaywrightTimeout:
                return Captured(200, None)
            except PlaywrightError as exc:
                raise PortalError(f"navigation failed: {exc}") from exc
        finally:
            try:
                await asyncio.wait_for(page.close(), 10)
            except Exception:
                log.debug("closing workday page failed", exc_info=True)


class WorkdayAdapter:
    name = "workday"

    def __init__(self, browser, session_factory, *, sleep: Callable[[float], Awaitable] = asyncio.sleep,
                 rng: random.Random | None = None, now: Callable[[], datetime] = now_utc,
                 pages: PageSource | None = None) -> None:
        self._pages: PageSource = pages or BrowserPageSource(browser)
        self._session_factory = session_factory
        self._sleep = sleep
        self._rng = rng or random.Random()
        self._now = now
        self._last_load: datetime | None = None
        self._cache: dict[tuple[int, str], tuple[datetime, list[JobPosting]]] = {}

    async def _gap(self) -> None:
        # Spacing between careers-page loads, across profiles as well as companies.
        if self._last_load is not None and self._now() - self._last_load < timedelta(seconds=GAP_SECONDS[1]):
            await self._sleep(self._rng.uniform(*GAP_SECONDS))

    async def _load(self, company: WorkdayCompany, query: str) -> list[JobPosting]:
        key = (company.id, query.lower())
        now = self._now()
        hit = self._cache.get(key)
        if hit and now - hit[0] < CACHE_TTL:
            return hit[1]
        await self._gap()
        url = company.careers_url + (f"?q={quote(query)}" if query else "")
        path = f"/wday/cxs/{company.tenant}/{company.site}/jobs"
        try:
            cap = await self._pages.capture(url, path=path, method="POST")
        finally:
            self._last_load = self._now()
        if cap.status in (429, 403):
            raise CompanyFailure(f"HTTP {cap.status} (rate limited or blocked)")
        if cap.status != 200 or cap.body is None:
            raise CompanyFailure("no jobs response (block page or timeout)" if cap.status == 200
                                 else f"HTTP {cap.status}")
        postings = parse_jobs(company, cap.body, self._now())
        self._cache[key] = (self._now(), postings)
        return postings

    async def discover(self, profile: ProfileSpec) -> list[JobPosting]:
        query = (profile.keywords[0].strip() if profile.keywords else "")
        now = self._now()
        with self._session_factory() as session:
            companies = list(session.scalars(
                select(WorkdayCompany).where(WorkdayCompany.enabled.is_(True)).order_by(WorkdayCompany.id)))
            due = [c for c in companies if c.next_scan_at is None or c.next_scan_at <= now]
            found: dict[str, JobPosting] = {}
            failures = 0
            for company in due:
                try:
                    postings = await self._load(company, query)
                except (CompanyFailure, PortalError) as exc:
                    failures += 1
                    company.fail_streak += 1
                    delay = min(BACKOFF_BASE * 2 ** (company.fail_streak - 1), BACKOFF_MAX)
                    company.next_scan_at = self._now() + delay
                    company.last_error = str(exc)[:500]
                    log.warning("Workday %s failed: %s", company.name, exc)
                else:
                    company.fail_streak = 0
                    company.last_error = ""
                    company.last_scan_at = self._now()
                    for p in postings:
                        found.setdefault(p.portal_job_id, p)
                session.commit()
        if due and failures == len(due):
            raise PortalError("All Workday companies failed")
        return list(found.values())

    async def fetch_details(self, posting: JobPosting) -> JobDetail:
        parts = urlparse(posting.url)
        segs = [s for s in parts.path.split("/") if s]
        # /<locale>/<site>/job/...
        site = segs[1] if len(segs) > 1 else ""
        tenant = posting.portal_job_id.split(":", 1)[0]
        cap = await self._pages.capture(posting.url, path=f"/wday/cxs/{tenant}/{site}/job/", method="GET")
        if cap.status != 200 or cap.body is None:
            raise PortalError(f"Workday detail unavailable (HTTP {cap.status})")
        return parse_detail(cap.body)

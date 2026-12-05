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
LOAD_BUDGET = timedelta(minutes=10)  # per discover() call; the scan timeout is 25 min
DETAIL_GAP_SECONDS = (20, 40)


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
        self._last_success: datetime | None = None
        self._company_last_load: dict[int, datetime] = {}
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
            self._last_load = self._company_last_load[company.id] = self._now()
        if cap.status in (429, 403):
            raise CompanyFailure(f"HTTP {cap.status} (rate limited or blocked)")
        if cap.status != 200 or cap.body is None:
            raise CompanyFailure("no jobs response (block page or timeout)" if cap.status == 200
                                 else f"HTTP {cap.status}")
        try:
            postings = parse_jobs(company, cap.body, self._now())
        except (AttributeError, TypeError, KeyError, ValueError) as exc:
            raise CompanyFailure(f"unreadable jobs response ({type(exc).__name__})") from exc
        self._cache[key] = (self._now(), postings)
        return postings

    def _record_failure(self, company: WorkdayCompany, exc: Exception) -> None:
        company.fail_streak += 1
        delay = min(BACKOFF_BASE * 2 ** (company.fail_streak - 1), BACKOFF_MAX)
        company.next_scan_at = self._now() + delay
        company.last_error = str(exc)[:500]
        log.warning("Workday %s failed: %s", company.name, exc)

    async def discover(self, profile: ProfileSpec) -> list[JobPosting]:
        query = (profile.keywords[0].strip() if profile.keywords else "")
        started = self._now()
        with self._session_factory() as session:
            companies = list(session.scalars(
                select(WorkdayCompany).where(WorkdayCompany.enabled.is_(True)).order_by(WorkdayCompany.id)))
            due = [c for c in companies if c.next_scan_at is None or c.next_scan_at <= started]
            # Never-scanned first, then least recently scanned.
            due.sort(key=lambda c: (c.last_scan_at is not None, c.last_scan_at or started))
            found: dict[str, JobPosting] = {}
            attempted = failures = 0
            for company in due:
                if self._now() - started >= LOAD_BUDGET:
                    log.info("Workday load budget spent; remaining companies wait for the next scan")
                    break
                attempted += 1
                try:
                    postings = await self._load(company, query)
                except (CompanyFailure, PortalError) as exc:
                    failures += 1
                    self._record_failure(company, exc)
                else:
                    company.fail_streak = 0
                    company.last_error = ""
                    company.last_scan_at = self._last_success = self._now()
                    for p in postings:
                        found.setdefault(p.portal_job_id, p)
                session.commit()
        recent_success = self._last_success is not None and self._now() - self._last_success < CACHE_TTL
        if attempted and failures == attempted and not recent_success:
            raise PortalError("All Workday companies failed")
        return list(found.values())

    async def fetch_details(self, posting: JobPosting) -> JobDetail:
        parts = urlparse(posting.url)
        segs = [s for s in parts.path.split("/") if s]
        # /<locale>/<site>/job/...
        site = segs[1] if len(segs) > 1 else ""
        tenant = posting.portal_job_id.split(":", 1)[0]
        with self._session_factory() as session:
            company = session.scalar(select(WorkdayCompany).where(
                WorkdayCompany.host == (parts.hostname or "").lower(), WorkdayCompany.site == site))
            if company is not None and company.fail_streak > 0 and company.next_scan_at \
                    and company.next_scan_at > self._now():
                raise PortalError(f"{company.name} is backed off until {company.next_scan_at:%H:%M}")
            cid = company.id if company is not None else None
            last = self._company_last_load.get(cid) if cid is not None else None
            if last is not None:
                wait = self._rng.uniform(*DETAIL_GAP_SECONDS) - (self._now() - last).total_seconds()
                if wait > 0:
                    await self._sleep(wait)
            try:
                cap = await self._pages.capture(posting.url, path=f"/wday/cxs/{tenant}/{site}/job/", method="GET")
            finally:
                self._last_load = self._now()
                if cid is not None:
                    self._company_last_load[cid] = self._last_load
            if cap.status in (429, 403):
                if company is not None:
                    self._record_failure(company, CompanyFailure(f"detail HTTP {cap.status} (rate limited or blocked)"))
                    session.commit()
                raise PortalError(f"Workday detail blocked (HTTP {cap.status})")
        if cap.status != 200 or cap.body is None:
            raise PortalError(f"Workday detail unavailable (HTTP {cap.status})")
        try:
            return parse_detail(cap.body)
        except (AttributeError, TypeError) as exc:
            raise PortalError("Workday detail unreadable") from exc

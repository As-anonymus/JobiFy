from __future__ import annotations

import asyncio
import random

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page
from playwright.async_api import TimeoutError as PlaywrightTimeout

from jobapp.browser import BrowserManager
from jobapp.matching import ProfileSpec
from jobapp.portals.base import JobDetail, JobPosting, PortalError, PortalNeedsLogin
from jobapp.portals.naukri.filters import build_search_url
from jobapp.portals.naukri.parse import parse_job_detail, parse_search_response
from jobapp.portals.text import extract_emails

SEARCH_MARKER = "/jobapi/v3/search"
DETAIL_MARKER = "/jobapi/v4/job/"
PAGE_SIZE = 20
TIMEOUT_MS = 20_000


def _is_login_wall(status: int, final_url: str) -> bool:
    return "/nlogin" in final_url or "/login" in final_url or status in (401, 403)


class NaukriAdapter:
    name = "naukri"

    def __init__(self, browser: BrowserManager, max_pages: int = 2, rng: random.Random | None = None) -> None:
        self._browser = browser
        self._max_pages = max_pages
        self._rng = rng or random.Random()

    async def _capture_json(self, page: Page, url: str, marker: str) -> tuple[int, dict | None, str]:
        try:
            async with page.expect_response(lambda r: marker in r.url, timeout=TIMEOUT_MS) as info:
                await page.goto(url, wait_until="domcontentloaded")
            response = await info.value
            try:
                data = await response.json()
            except Exception:
                data = None
            return response.status, data, page.url
        except PlaywrightTimeout:
            # No matching response: a redirect to a login page is still informative.
            return 200, None, page.url
        except PlaywrightError as exc:
            raise PortalError(f"navigation failed: {exc}") from exc

    def _pick_keywords(self, profile: ProfileSpec) -> list[str]:
        keywords = list(profile.keywords)
        if len(keywords) <= 2:
            return keywords
        return [keywords[0], self._rng.choice(keywords[1:])]

    async def _search_keyword(self, page: Page, profile: ProfileSpec, keyword: str) -> list[JobPosting]:
        found: list[JobPosting] = []
        for n in range(1, self._max_pages + 1):
            status, data, final_url = await self._capture_json(page, build_search_url(profile, keyword, n), SEARCH_MARKER)
            if _is_login_wall(status, final_url):
                raise PortalNeedsLogin("Naukri login required")
            if status != 200:
                raise PortalError(f"search returned HTTP {status}")
            if data is None:
                raise PortalError("no search response received")
            postings, skipped = parse_search_response(data)
            found.extend(postings)
            if len(postings) + skipped < PAGE_SIZE or n == self._max_pages:
                break
            await asyncio.sleep(random.uniform(4, 9))
        return found

    async def discover(self, profile: ProfileSpec) -> list[JobPosting]:
        ctx = await self._browser.context(self.name)
        page = await ctx.new_page()
        found: dict[str, JobPosting] = {}
        try:
            for i, keyword in enumerate(self._pick_keywords(profile)):
                if i > 0:
                    await asyncio.sleep(random.uniform(20, 60))
                for posting in await self._search_keyword(page, profile, keyword):
                    found.setdefault(posting.portal_job_id, posting)
        finally:
            await self._close(page)
        return list(found.values())

    async def fetch_details(self, posting: JobPosting) -> JobDetail:
        ctx = await self._browser.context(self.name)
        page = await ctx.new_page()
        try:
            status, data, final_url = await self._capture_json(page, posting.url, DETAIL_MARKER)
        finally:
            await self._close(page)
        if _is_login_wall(status, final_url):
            raise PortalNeedsLogin("Naukri login required")
        if status == 200 and data is not None:
            return parse_job_detail(data)
        return JobDetail(description=posting.description, emails=extract_emails(posting.description))

    @staticmethod
    async def _close(page) -> None:
        close = getattr(page, "close", None)
        if close is not None:
            try:
                await close()
            except PlaywrightError:
                pass

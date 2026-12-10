"""LinkedIn Easy Apply adapter. Discovery is Apify's job (jobapp.portals.apify_sources), so this
adapter only applies and is registered with the apply queue, never with the scanner."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import TYPE_CHECKING

from playwright.async_api import Error as PlaywrightError

from jobapp.browser import BrowserManager
from jobapp.config import Settings
from jobapp.portals.base import ApplyResult, PortalNeedsLogin, is_linkedin_url
from jobapp.portals.linkedin import easy_apply

if TYPE_CHECKING:
    from jobapp.answers import AnswerBank
    from jobapp.models import Job

GOTO_TIMEOUT_MS = 30_000
APPLY_DEADLINE_SECONDS = 300
SCREENSHOT_TIMEOUT_MS = 10_000
CLOSE_TIMEOUT_SECONDS = 10


class LinkedInAdapter:
    name = "linkedin"

    def __init__(self, browser: BrowserManager, settings: Settings) -> None:
        self._browser = browser
        self._settings = settings

    async def discover(self, profile):
        raise NotImplementedError("LinkedIn discovery is done by the Apify source")

    async def fetch_details(self, posting):
        raise NotImplementedError("LinkedIn discovery is done by the Apify source")

    async def apply(self, job: Job, bank: AnswerBank) -> ApplyResult:
        """Easy Apply in the app's own logged-in LinkedIn Chrome. Raises PortalNeedsLogin on a
        checkpoint, authwall, login page or CAPTCHA; every other problem is a `failed` result."""
        url = job.external_url if is_linkedin_url(job.external_url) else job.url
        ctx = await self._browser.context(self.name)
        page = await ctx.new_page()
        try:
            try:
                async with asyncio.timeout(APPLY_DEADLINE_SECONDS):
                    try:
                        await page.goto(url, wait_until="domcontentloaded", timeout=GOTO_TIMEOUT_MS)
                    except PlaywrightError as exc:
                        return ApplyResult("failed", reason=f"Could not open the job page: {exc}")
                    result = await easy_apply.apply_on_page(page, bank, self._settings.resume_path, job.company)
            except PortalNeedsLogin:
                raise
            except TimeoutError:
                result = ApplyResult("failed", reason=f"Apply took longer than {APPLY_DEADLINE_SECONDS} s")
            except Exception as e:
                result = ApplyResult("failed", reason=f"Unexpected error: {str(e) or type(e).__name__}")
            if result.outcome != "applied" and result.screenshot is None and result.external_url is None:
                result = replace(result, screenshot=await self._screenshot(page))
            return result
        finally:
            await self._close(page)

    @staticmethod
    async def _screenshot(page) -> bytes | None:
        try:
            return await page.screenshot(timeout=SCREENSHOT_TIMEOUT_MS)
        except PlaywrightError:
            return None

    @staticmethod
    async def _close(page) -> None:
        try:
            await asyncio.wait_for(page.close(), timeout=CLOSE_TIMEOUT_SECONDS)
        except (PlaywrightError, TimeoutError):
            pass

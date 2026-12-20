"""Instahyre robot, in the app's own signed-in Chrome (owner's design, 2026-12-15).

Discovery reads the owner's "matching" feed (Instahyre's picks for their profile) through the page, the same
GETs Instahyre's own page makes, then each job's public detail for the jobs that pass the profile's filters.
Apply opens the job's page and clicks "Apply now", as the owner would; it is Applied only when Instahyre
answers the apply request with success."""
from __future__ import annotations

import asyncio
import logging
import random
import re
from dataclasses import replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Awaitable, Callable
from urllib.parse import urlparse

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page
from playwright.async_api import TimeoutError as PlaywrightTimeout

from jobapp.browser import open_page
from jobapp.matching import ProfileSpec, reject_reason
from jobapp.portals.base import ApplyResult, JobDetail, JobPosting, PortalChallenge, PortalError, PortalNeedsLogin
from jobapp.portals.closed import CLOSED_REASON, page_says_closed
from jobapp.portals.instahyre.inbox import (
    CONVERSATIONS_PATH, InboxMessage, messages_path, parse_conversations, parse_messages)
from jobapp.portals.instahyre.parse import (
    APPLY_MARKER, BASE, MATCHING_PAGE, detail_path, feed_path, parse_feed, with_detail)
from jobapp.portals.text import extract_emails
from jobapp.timeutil import now_utc

if TYPE_CHECKING:
    from jobapp.answers import AnswerBank
    from jobapp.models import Job

log = logging.getLogger(__name__)

NEEDS_LOGIN = "Instahyre needs you to sign in — run the Instahyre sign-in helper"
# The click went out but Instahyre's answer never came: it may have applied, so it is never retried.
SUBMIT_UNCONFIRMED = "Submitted — no confirmation seen; check Instahyre's applied jobs"
# The click sent nothing (twice): not applied, so it is tried again later ("No apply response" is temporary).
NOT_SENT = "No apply response: 'Apply now' didn't react, nothing was sent"
LOAD_WAIT_MS = 15_000  # the page's scripts must be in before Apply now does anything
SETTLE_S = (1.0, 2.0)
TIMEOUT_MS = 20_000
BUTTON_WAIT_MS = 10_000
APPLY_RESPONSE_MS = 15_000
APPLY_DEADLINE_SECONDS = 120  # two clicks and a reload must fit
SCREENSHOT_TIMEOUT_MS = 10_000
CLOSE_TIMEOUT_SECONDS = 10
MAX_FEED_PAGES = 15
INBOX_EVERY = timedelta(minutes=30)  # Instahyre scans every 15-25 min: the Inbox is read every other scan or so
MAX_CONVERSATIONS_READ = 5  # changed conversations read per pass; the rest wait for the next
INBOX_GAP_S = (1.5, 3.5)
FEED_GAP_S = (2.0, 5.0)
DETAIL_GAP_S = (1.5, 4.0)
CHALLENGE_TEXT = ("Verify you are human", "Additional Verification Required")
_APPLY_NOW = re.compile(r"^\s*apply now\s*$", re.I)
_APPLIED = re.compile(r"^\s*applied\s*$", re.I)

_GET_JSON = """async (path) => {
  const r = await fetch(path, {credentials: 'include', headers: {'Accept': 'application/json'}});
  let body = null;
  try { body = await r.json(); } catch (e) {}
  return {status: r.status, body};
}"""


def _signed_out(url: str) -> bool:
    return urlparse(url).path.startswith(("/login", "/signup"))


class InstahyreAdapter:
    name = "instahyre"
    # Discovery already reads each candidate's detail: fetch_details makes no network call.
    details_inline = True

    def __init__(self, browser, max_pages: int = MAX_FEED_PAGES,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep, rng: random.Random | None = None) -> None:
        self._browser = browser
        self._max_pages = max_pages
        self._sleep = sleep
        self._rng = rng or random.Random()

    async def _pause(self, span: tuple[float, float]) -> None:
        await self._sleep(self._rng.uniform(*span))

    async def _get_json(self, page: Page, path: str) -> tuple[int, object]:
        try:
            got = await page.evaluate(_GET_JSON, path)
        except PlaywrightError as exc:
            raise PortalError(f"Instahyre request failed: {exc}") from exc
        return int(got.get("status") or 0), got.get("body")

    async def _check_page(self, page: Page) -> None:
        if _signed_out(page.url):
            raise PortalNeedsLogin(NEEDS_LOGIN)
        try:
            title = await page.title()
            text = await page.content()
        except PlaywrightError:
            return
        if "Just a moment" in title or any(c in text for c in CHALLENGE_TEXT):
            raise PortalChallenge("Instahyre security check needs the owner")

    async def discover(self, profile: ProfileSpec) -> list[JobPosting]:
        ctx = await self._browser.context(self.name)
        page = await open_page(ctx)
        try:
            try:
                await page.goto(MATCHING_PAGE, wait_until="domcontentloaded", timeout=TIMEOUT_MS)
            except PlaywrightError as exc:
                raise PortalError(f"navigation failed: {exc}") from exc
            await self._check_page(page)
            found: dict[str, JobPosting] = {}
            path: str | None = feed_path(0)
            for n in range(self._max_pages):
                if n:
                    await self._pause(FEED_GAP_S)
                status, body = await self._get_json(page, path)
                if status in (401, 403):
                    raise PortalNeedsLogin(NEEDS_LOGIN)
                if status != 200:
                    if n == 0:
                        raise PortalError(f"matching feed returned HTTP {status}")
                    log.warning("Instahyre feed page %d returned HTTP %s; keeping earlier pages", n, status)
                    break
                jobs, path = parse_feed(body)
                for j in jobs:
                    found.setdefault(j.portal_job_id, j)
                if not path:
                    break
            now = now_utc()
            out = []
            for posting in found.values():
                # Only jobs the profile would keep are worth a detail read (its text and experience range).
                if reject_reason(posting, profile, now, check_score=False) is None:
                    await self._pause(DETAIL_GAP_S)
                    status, body = await self._get_json(page, detail_path(posting.portal_job_id))
                    if status == 200:
                        posting = with_detail(posting, body)
                out.append(posting)
            return out
        finally:
            await self._close(page)

    def inbox_due(self, now: datetime) -> bool:
        due = getattr(self, "_inbox_next", None)
        return due is None or now >= due

    async def read_inbox(self, now: datetime, known_keys: set[tuple[str, str]]) -> list[InboxMessage]:
        """The recruiters' messages in conversations that changed since the last read (known_keys holds
        (conversation id, key) pairs already stored). GETs only, as the Inbox page makes them."""
        self._inbox_next = now + INBOX_EVERY  # a failed read waits too
        ctx = await self._browser.context(self.name)
        page = await open_page(ctx)
        try:
            try:
                await page.goto(f"{BASE}/candidate/inbox/", wait_until="domcontentloaded", timeout=TIMEOUT_MS)
            except PlaywrightError as exc:
                raise PortalError(f"navigation failed: {exc}") from exc
            await self._check_page(page)
            status, body = await self._get_json(page, CONVERSATIONS_PATH)
            if status in (401, 403):
                raise PortalNeedsLogin(NEEDS_LOGIN)
            if status != 200:
                raise PortalError(f"Inbox returned HTTP {status}")
            changed = [c for c in parse_conversations(body) if (c.id, c.key) not in known_keys]
            out: list[InboxMessage] = []
            for conv in changed[:MAX_CONVERSATIONS_READ]:
                await self._pause(INBOX_GAP_S)
                status, body = await self._get_json(page, messages_path(conv.id))
                if status == 200:
                    out.extend(parse_messages(body, conv))
            return out
        finally:
            await self._close(page)

    async def fetch_details(self, posting: JobPosting) -> JobDetail:
        return JobDetail(description=posting.description, emails=extract_emails(posting.description))

    async def apply(self, job: Job, bank: AnswerBank | None = None, *, takeover=None) -> ApplyResult:
        ctx = await self._browser.context(self.name)
        page = await open_page(ctx)
        try:
            try:
                async with asyncio.timeout(APPLY_DEADLINE_SECONDS):
                    result = await self._apply_on(page, job)
            except PortalNeedsLogin:
                raise
            except TimeoutError:
                result = ApplyResult("failed", reason=f"Apply took longer than {APPLY_DEADLINE_SECONDS} s")
            except Exception as e:
                result = ApplyResult("failed", reason=f"Unexpected error: {str(e) or type(e).__name__}")
            if result.outcome == "failed" and result.screenshot is None:
                result = replace(result, screenshot=await self._screenshot(page))
            return result
        finally:
            await self._close(page)

    async def _apply_on(self, page: Page, job: Job) -> ApplyResult:
        try:
            await page.goto(job.url, wait_until="domcontentloaded", timeout=TIMEOUT_MS)
        except PlaywrightError as exc:
            return ApplyResult("failed", reason=f"Could not open the job page: {exc}")
        button = page.locator("button, a").filter(has_text=_APPLY_NOW).filter(visible=True).first
        applied = page.locator("button, a, span").filter(has_text=_APPLIED).filter(visible=True).first
        try:
            await button.or_(applied).first.wait_for(state="visible", timeout=BUTTON_WAIT_MS)
        except PlaywrightTimeout:
            pass
        await self._check_page(page)  # a client-side bounce to sign in, or a security check
        if not await button.count():
            if await applied.count():
                return ApplyResult("applied")
            if await page_says_closed(page):
                return ApplyResult("failed", reason=CLOSED_REASON, closed=True)
            return ApplyResult("failed", reason="Apply button not found")
        await self._settle(page)
        sent: list = []

        def on_request(req) -> None:
            if APPLY_MARKER in req.url and req.method == "POST":
                sent.append(req)
        page.on("request", on_request)
        try:
            response = None
            for _ in range(2):  # a second click only when the first sent nothing at all
                try:
                    async with page.expect_response(lambda r: APPLY_MARKER in r.url and r.request.method == "POST",
                                                    timeout=APPLY_RESPONSE_MS) as info:
                        await button.click(timeout=TIMEOUT_MS)
                    response = await info.value
                    break
                except PlaywrightTimeout:
                    if sent:  # it went out unanswered: never clicked again; the page may say Applied by now
                        return ApplyResult("applied") if await self._shows_applied(page, job) else \
                            ApplyResult("failed", reason=SUBMIT_UNCONFIRMED)
                    if await applied.count():
                        return ApplyResult("applied")
                    if not await button.count():
                        break
                    log.info("Instahyre apply: Apply now sent nothing; clicking it once more")
                    await self._settle(page)
            if response is None:
                return ApplyResult("failed", reason=NOT_SENT)
        finally:
            page.remove_listener("request", on_request)
        if response.status in (401, 403):
            raise PortalNeedsLogin(NEEDS_LOGIN)
        if not response.ok:
            return ApplyResult("failed", reason=f"Submitted — Instahyre refused the apply (HTTP {response.status})")
        try:
            body = await response.json()
        except Exception:
            body = None
        if isinstance(body, dict) and body.get("success") is False:
            return ApplyResult("failed", reason=f"Submitted — Instahyre refused the apply: {body.get('message') or 'no reason'}")
        return ApplyResult("applied")

    async def _settle(self, page: Page) -> None:
        """Let the page finish loading (its Apply now handler comes with its scripts), then a short pause."""
        try:
            await page.wait_for_load_state("load", timeout=LOAD_WAIT_MS)
        except PlaywrightError:
            pass
        await self._sleep(self._rng.uniform(*SETTLE_S))

    async def _shows_applied(self, page: Page, job: Job) -> bool:
        """The job page, opened again, shows Applied (Instahyre took the apply whose answer was lost)."""
        try:
            await page.goto(job.url, wait_until="domcontentloaded", timeout=TIMEOUT_MS)
            applied = page.locator("button, a, span").filter(has_text=_APPLIED).filter(visible=True).first
            await applied.wait_for(state="visible", timeout=BUTTON_WAIT_MS)
            return True
        except PlaywrightError:
            return False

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


__all__ = ["InstahyreAdapter", "BASE"]

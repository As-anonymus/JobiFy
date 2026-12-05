from __future__ import annotations

import asyncio
import logging
import random
import re
from dataclasses import replace
from datetime import datetime, timezone
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page
from playwright.async_api import TimeoutError as PlaywrightTimeout

from jobapp.browser import BrowserManager
from jobapp.matching import ProfileSpec
from jobapp.portals.base import ApplyResult, JobDetail, JobPosting, PortalError, PortalNeedsLogin
from jobapp.portals.naukri import selectors as S
from jobapp.portals.naukri.chatbot import ApplyTraffic, Delay, PlaywrightChatbotPage, human_delay, run_chatbot
from jobapp.portals.naukri.filters import build_search_url
from jobapp.portals.naukri.invites import parse_invites
from jobapp.portals.naukri.parse import parse_job_detail, parse_search_response
from jobapp.portals.text import extract_emails

if TYPE_CHECKING:
    from jobapp.answers import AnswerBank
    from jobapp.models import Job

log = logging.getLogger(__name__)

SEARCH_MARKER = "/jobapi/v3/search"
DETAIL_MARKER = S.JOB_DETAIL_ENDPOINT
PAGE_SIZE = 20
TIMEOUT_MS = 20_000
# Whole apply (page load + chatbot); well inside the queue's 300 s budget.
APPLY_DEADLINE_SECONDS = 240
BUTTON_SETTLE_MS = 1_500  # wait for the job-detail response (or this long) before reading the button
CLICK_TIMEOUT_MS = 5_000
SCREENSHOT_TIMEOUT_MS = 10_000
CLOSE_TIMEOUT_SECONDS = 10
INVITE_NOT_FOUND = "Invite not found in the Naukri inbox"
PANE_NOT_THIS_JOB = "Invite pane did not show this job"
UNDISCLOSED = "undisclosed company"
NOT_THIS_JOB = "Page is not this job (redirected?)"
# Inbox mail ids are hex; the card selector is built from one, so anything else is refused.
_MAIL_ID = re.compile(r"[0-9a-f]{16,64}")


def _is_login_wall(status: int, final_url: str) -> bool:
    return "/nlogin" in final_url or "/login" in final_url or status in (401, 403)


def _is_this_job(job_id: str, page_url: str) -> bool:
    """The live page is this job: real job URLs end their path with the job id."""
    return re.search(rf"(?<!\d){re.escape(job_id)}(?!\d)", urlparse(page_url).path) is not None


class NaukriAdapter:
    name = "naukri"

    def __init__(self, browser: BrowserManager, max_pages: int = 2, rng: random.Random | None = None,
                 apply_delay: Delay | None = None) -> None:
        self._browser = browser
        self._max_pages = max_pages
        self._rng = rng or random.Random()
        self._apply_delay = apply_delay or human_delay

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
        keywords: list[str] = []
        seen: set[str] = set()
        for kw in profile.keywords:
            kw = kw.strip()
            if kw and kw.lower() not in seen:
                seen.add(kw.lower())
                keywords.append(kw)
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
                try:
                    postings = await self._search_keyword(page, profile, keyword)
                except PortalNeedsLogin:
                    raise
                except PortalError as exc:
                    if i == 0:
                        raise
                    log.warning("Naukri search for %r failed (%s); keeping earlier results", keyword, exc)
                    continue
                for posting in postings:
                    found.setdefault(posting.portal_job_id, posting)
        finally:
            await self._close(page)
        return list(found.values())

    async def discover_invites(self) -> list[JobPosting]:
        """Unapplied recruiter invites on page 1 of the Naukri inbox (the page loads its own list)."""
        ctx = await self._browser.context(self.name)
        page = await ctx.new_page()
        try:
            status, data, final_url = await self._capture_json(page, S.INBOX_URL, S.INVITES_MARKER)
        finally:
            await self._close(page)
        if _is_login_wall(status, final_url):
            raise PortalNeedsLogin("Naukri login required")
        if status != 200:
            raise PortalError(f"invites returned HTTP {status}")
        if data is None:
            raise PortalError("no invites response received")
        return parse_invites(data, datetime.now(timezone.utc))

    async def fetch_details(self, posting: JobPosting) -> JobDetail:
        if posting.invite is not None:
            # The inbox list already carries the whole recruiter message; its URL is not a job page.
            return JobDetail(description=posting.description, emails=extract_emails(posting.description),
                             complete=True)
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
        return JobDetail(description=posting.description, emails=extract_emails(posting.description),
                         complete=False)

    async def apply(self, job: Job, bank: AnswerBank) -> ApplyResult:
        """Apply on the job page in the portal's own Chrome. Raises PortalNeedsLogin on a login wall
        or challenge; every other problem is a `failed` result with a reason and a screenshot."""
        ctx = await self._browser.context(self.name)
        page = await ctx.new_page()
        traffic = ApplyTraffic(job.portal_job_id)
        page.on("response", traffic.on_response)
        try:
            try:
                async with asyncio.timeout(APPLY_DEADLINE_SECONDS):
                    result = await self._apply_on(page, job, bank, traffic)
                if result.outcome == "failed" and traffic.auth_failed():
                    raise PortalNeedsLogin("Naukri login required")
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
            page.remove_listener("response", traffic.on_response)
            traffic.close()
            await self._close(page)

    async def _apply_on(self, page: Page, job: Job, bank: AnswerBank, traffic: ApplyTraffic) -> ApplyResult:
        if getattr(job, "invite_mail_id", None):
            return await self._apply_invite(page, job, bank, traffic)
        try:
            response = await page.goto(job.url, wait_until="domcontentloaded", timeout=TIMEOUT_MS)
        except PlaywrightError as exc:
            return ApplyResult("failed", reason=f"Could not open the job page: {exc}")
        if _is_login_wall(response.status if response else 200, page.url):
            raise PortalNeedsLogin("Naukri login required")
        await self._raise_if_challenge(page)
        # Let the page settle (its job-detail response, or a short wait) before judging it.
        await _wait_for(lambda: bool(traffic.detail_urls), BUTTON_SETTLE_MS)
        if _is_login_wall(200, page.url):  # a client-side bounce to the login page
            raise PortalNeedsLogin("Naukri login required")
        if not _is_this_job(str(job.portal_job_id), page.url):
            return ApplyResult("failed", reason=NOT_THIS_JOB)

        state, text = await self._button_state(page)
        if state == "login":
            raise PortalNeedsLogin("Naukri login required")
        if state == "applied":
            return ApplyResult("applied")
        if state == "company":
            return ApplyResult("failed", reason="Redirects to company site")
        if state == "missing":
            await self._raise_if_challenge(page)
            return ApplyResult("failed", reason="Apply button not found")
        if state == "other":
            return ApplyResult("failed", reason=f"Apply button says '{text}'")

        if not _is_this_job(str(job.portal_job_id), page.url):  # re-checked on the live URL right before clicking
            return ApplyResult("failed", reason=NOT_THIS_JOB)
        await page.locator(S.APPLY_BUTTON).first.click(timeout=CLICK_TIMEOUT_MS)
        return await self._after_apply_click(page, job, bank, traffic)

    async def _apply_invite(self, page: Page, job: Job, bank: AnswerBank, traffic: ApplyTraffic) -> ApplyResult:
        """Apply to a direct invite from its card in the Naukri inbox (never by a direct endpoint call)."""
        mail_id = str(job.invite_mail_id)
        if not _MAIL_ID.fullmatch(mail_id):
            return ApplyResult("failed", reason="Invalid invite mail id")
        try:
            response = await page.goto(S.INBOX_URL, wait_until="domcontentloaded", timeout=TIMEOUT_MS)
        except PlaywrightError as exc:
            return ApplyResult("failed", reason=f"Could not open the Naukri inbox: {exc}")
        if _is_login_wall(response.status if response else 200, page.url):
            raise PortalNeedsLogin("Naukri login required")
        await self._raise_if_challenge(page)
        # Wait for the card list once; then the invite is either in it or gone (older than page 1, deleted).
        try:
            await page.locator(S.INVITE_CARDS).first.wait_for(state="attached", timeout=TIMEOUT_MS)
        except PlaywrightTimeout:
            if _is_login_wall(200, page.url):
                raise PortalNeedsLogin("Naukri login required")
            await self._raise_if_challenge(page)
            return ApplyResult("failed", reason=INVITE_NOT_FOUND)
        card = page.locator(f'{S.INVITE_CARDS}[id="{mail_id}"]')
        if not await card.count():
            return ApplyResult("failed", reason=INVITE_NOT_FOUND)
        await card.first.click(timeout=CLICK_TIMEOUT_MS)
        if not await _wait_for_async(lambda: self._pane_shows(page, job), TIMEOUT_MS):
            await self._raise_if_challenge(page)
            return ApplyResult("failed", reason=PANE_NOT_THIS_JOB)
        tag = card.first.locator(S.INVITE_APPLIED_TAG)
        if await tag.count() and S.APPLIED_TEXT_RE.match(" ".join((await tag.first.inner_text(timeout=CLICK_TIMEOUT_MS)).split())):
            return ApplyResult("applied")
        button = page.locator(S.INVITE_APPLY_BUTTON)
        if not await button.count():
            await self._raise_if_challenge(page)
            return ApplyResult("failed", reason="Apply button not found")
        text = " ".join((await button.first.inner_text(timeout=CLICK_TIMEOUT_MS)).split())
        if S.APPLIED_TEXT_RE.match(text):
            return ApplyResult("applied")
        if text.lower() != S.APPLY_TEXT:
            return ApplyResult("failed", reason=f"Apply button says '{text}'")
        if not await self._pane_shows(page, job):  # re-checked right before clicking, like _is_this_job
            return ApplyResult("failed", reason=PANE_NOT_THIS_JOB)
        await button.first.click(timeout=CLICK_TIMEOUT_MS)
        return await self._after_apply_click(page, job, bank, traffic)

    @staticmethod
    async def _pane_shows(page: Page, job: Job) -> bool:
        """The details pane's heading is this invite's job: the title matches, and so does the company
        (containment either way) unless the company was undisclosed."""
        try:
            titles = page.locator(S.INVITE_PANE_TITLE)
            if not await titles.count() or _norm(await titles.first.inner_text(timeout=CLICK_TIMEOUT_MS)) != _norm(job.title):
                return False
            company = _norm(getattr(job, "company", ""))
            if not company or company == UNDISCLOSED:
                return True
            companies = page.locator(S.INVITE_PANE_COMPANY)
            if not await companies.count():
                return False
            shown = _norm(await companies.first.inner_text(timeout=CLICK_TIMEOUT_MS))
            return bool(shown) and (company in shown or shown in company)
        except PlaywrightError:
            return False

    async def _after_apply_click(self, page: Page, job: Job, bank: AnswerBank, traffic: ApplyTraffic) -> ApplyResult:
        """Everything after the Apply click, shared by job pages and inbox invites: the apply response,
        instant apply or the chatbot. Nothing is "applied" unless Naukri confirmed it."""
        if not await _wait_for(lambda: traffic.apply_status is not None, TIMEOUT_MS):
            if _is_login_wall(200, page.url):
                raise PortalNeedsLogin("Naukri login required")
            await self._raise_if_challenge(page)
            return ApplyResult("failed", reason="No apply response from Naukri")
        if traffic.apply_status in (401, 403):
            raise PortalNeedsLogin("Naukri login required")
        chatbot = PlaywrightChatbotPage(page, traffic)
        if traffic.apply_body is None:
            # The body can be lost when the page navigates straight to its confirmation (instant
            # apply); only a confirmation whose URL names this job counts then.
            if traffic.apply_status == 200 and await chatbot.outcome() == "applied":
                return ApplyResult("applied")
            return ApplyResult("failed", reason=f"Unexpected apply response (HTTP {traffic.apply_status})")
        if not traffic.names_this_job():
            return ApplyResult("failed", reason="Unexpected apply response (not this job)")
        if traffic.instant_applied():
            if await chatbot.outcome() == "error":  # lets the page reach its confirmation before we close it
                return ApplyResult("failed", reason=chatbot.failure_reason() or "Chatbot reported an error")
            return ApplyResult("applied")
        if (failure := traffic.apply_failure()) is not None:
            return ApplyResult("failed", reason=failure)
        if traffic.latest_turn() is not None:
            try:
                await page.locator(S.DRAWER).last.wait_for(state="visible", timeout=TIMEOUT_MS)
            except PlaywrightTimeout:
                return ApplyResult("failed", reason="Chatbot did not open")
            return await run_chatbot(chatbot, bank, self._apply_delay)
        if await chatbot.outcome() == "applied":
            return ApplyResult("applied")
        return ApplyResult("failed", reason="Unexpected apply response")

    @staticmethod
    async def _button_state(page: Page) -> tuple[str, str]:
        """R10: ok only for an apply button reading exactly "Apply"; never guess otherwise."""
        try:
            await page.locator(f"{S.APPLY_BUTTON}, {S.ALREADY_APPLIED}, {S.COMPANY_SITE_BUTTON}").first.wait_for(
                state="attached", timeout=TIMEOUT_MS)
        except PlaywrightTimeout:
            return "missing", ""
        marker = page.locator(S.ALREADY_APPLIED)
        if await marker.count():
            if S.APPLIED_TEXT_RE.match((await marker.first.inner_text(timeout=CLICK_TIMEOUT_MS)).strip()):
                return "applied", ""
        button = page.locator(S.APPLY_BUTTON)
        text = " ".join((await button.first.inner_text(timeout=CLICK_TIMEOUT_MS)).split()) if await button.count() else ""
        if S.APPLIED_TEXT_RE.match(text):
            return "applied", text
        header_texts = await page.locator(S.HEADER_BUTTONS).all_inner_texts()
        if (await page.locator(S.COMPANY_SITE_BUTTON).count()
                or any(S.COMPANY_SITE_TEXT_RE.search(t) for t in [text, *header_texts])):
            return "company", text
        if S.LOGIN_TEXT_RE.search(text):
            return "login", text
        if not text and not await button.count():
            return "missing", ""
        return ("ok" if text.lower() == S.APPLY_TEXT else "other"), text

    @staticmethod
    async def _raise_if_challenge(page: Page) -> None:
        for selector in (S.CAPTCHA, S.OTP_INPUT):
            if await page.locator(selector).filter(visible=True).count():
                raise PortalNeedsLogin("Naukri challenge (CAPTCHA or OTP) needs the owner")

    @staticmethod
    async def _screenshot(page) -> bytes | None:
        try:
            return await page.screenshot(timeout=SCREENSHOT_TIMEOUT_MS)
        except PlaywrightError:
            return None

    @staticmethod
    async def _close(page) -> None:
        close = getattr(page, "close", None)
        if close is not None:
            try:
                await asyncio.wait_for(close(), timeout=CLOSE_TIMEOUT_SECONDS)
            except (PlaywrightError, TimeoutError):
                pass


def _norm(text: str) -> str:
    return " ".join(str(text or "").split()).lower()


async def _wait_for_async(condition, timeout_ms: int, poll: float = 0.2) -> bool:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_ms / 1000
    while not await condition():
        if loop.time() >= deadline:
            return False
        await asyncio.sleep(poll)
    return True


async def _wait_for(condition, timeout_ms: int, poll: float = 0.2) -> bool:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_ms / 1000
    while not condition():
        if loop.time() >= deadline:
            return False
        await asyncio.sleep(poll)
    return True

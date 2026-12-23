from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import time
from dataclasses import replace
from datetime import datetime, timezone
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page
from playwright.async_api import TimeoutError as PlaywrightTimeout

from jobapp.browser import BrowserManager, open_page
from jobapp.matching import ProfileSpec
from jobapp.portals.closed import CLOSED_REASON, page_says_closed
from jobapp.portals.base import ApplyResult, JobDetail, JobPosting, PortalChallenge, PortalError, PortalNeedsLogin
from jobapp.portals.naukri import selectors as S
from jobapp.takeover import TakeoverSession, challenge_result, drive, submit_guard
from jobapp.portals.naukri.chatbot import ApplyTraffic, Delay, PlaywrightChatbotPage, human_delay, run_chatbot
from jobapp.portals.naukri.filters import build_search_url
from jobapp.portals.naukri.invites import parse_invites
from jobapp.portals.naukri.parse import parse_job_detail, parse_neo_response, parse_search_response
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
# Pause before each Recommended Jobs tab click, in seconds (a person reading the previous tab).
RECO_TAB_PAUSE_S = (2, 5)
_TAB_COUNT = re.compile(r"\s*\(\s*[\d,]*\s*\)\s*$")


def _is_login_wall(status: int, final_url: str) -> bool:
    return "/nlogin" in final_url or "/login" in final_url or status in (401, 403)


NEO_INTERVAL_S = 12 * 3600  # Neo's picks are read twice a day at most


def _is_neo(response) -> bool:
    return (S.NEO_MARKER in response.url and urlparse(response.url).path.endswith(S.NEO_ANSWER)
            and response.request.method == "GET")


def _neo_message(data) -> dict:
    """The agent message inside a Neo reply ({} when it has another shape)."""
    message = data.get("data") if isinstance(data, dict) else None
    return message if isinstance(message, dict) else {}


def _neo_has_jobs(message: dict) -> bool:
    inner = message.get("data")
    return isinstance(inner, dict) and isinstance(inner.get("jobList"), list)


def _neo_offers_missed(message: dict) -> bool:
    actions = message.get("action")
    return isinstance(actions, list) and S.NEO_MISSED_ACTION in actions


def _is_reco(response) -> bool:
    return S.RECO_MARKER in response.url


def _cluster_key(cluster) -> str:
    if cluster is None or isinstance(cluster, str):
        return S.RECO_CLUSTERS.get(cluster, S.RECO_OTHER)
    return S.RECO_OTHER


def _reco_key(request) -> str:
    """The found_via key of a recom-jobs request: its body's clusterId through S.RECO_CLUSTERS."""
    try:
        body = json.loads(request.post_data or "")
    except (TypeError, ValueError):
        return S.RECO_OTHER
    return _cluster_key(body["clusterId"]) if isinstance(body, dict) and "clusterId" in body else S.RECO_OTHER


def _tab_name(text: str) -> str:
    """ "Handpicked for you (74)" -> "handpicked for you" """
    return _TAB_COUNT.sub("", " ".join(text.split())).lower()


def _cluster_keys(data: dict) -> dict[str, str]:
    """Tab name -> found_via key, from a recom-jobs response's recommendedClusters."""
    clusters = data.get("recommendedClusters")
    if not isinstance(clusters, list):
        return {}
    return {_tab_name(c["clusterName"]): _cluster_key(c.get("clusterId"))
            for c in clusters if isinstance(c, dict) and isinstance(c.get("clusterName"), str)}


async def _reco_body(response) -> tuple[int, str, dict | None]:
    try:
        data = await response.json()
    except Exception:
        data = None
    return response.status, _reco_key(response.request), data if isinstance(data, dict) else None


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
        self._takeover: TakeoverSession | None = None
        self._neo_next = 0.0  # monotonic time of the next Neo read (in memory: a restart reads it once more)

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
        page = await open_page(ctx)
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
        page = await open_page(ctx)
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
        self._log_inbox(data)
        return [replace(p, found_via="invite") for p in parse_invites(data, datetime.now(timezone.utc))]

    def applies_due(self, now: datetime) -> bool:
        due = getattr(self, "_applies_next", None)
        return due is None or now >= due

    async def read_applies(self, now: datetime):
        """Recruiter actions on the newest applies, or None when read less than APPLIES_EVERY_HOURS ago."""
        from datetime import timedelta

        from jobapp.portals.naukri.applies import NAUKRI_TZ, parse_applies

        if not self.applies_due(now):
            return None
        self._applies_next = now + timedelta(hours=S.APPLIES_EVERY_HOURS)  # a failed read waits too
        ctx = await self._browser.context(self.name)
        page = await open_page(ctx)
        try:
            status, data, final_url = await self._capture_json(page, S.APPLIES_URL, S.APPLIES_MARKER)
        finally:
            await self._close(page)
        if _is_login_wall(status, final_url):
            raise PortalNeedsLogin("Naukri login required")
        if status != 200 or data is None:
            raise PortalError(f"applies page returned {'HTTP ' + str(status) if status != 200 else 'no list'}")
        return parse_applies(data, NAUKRI_TZ)

    @staticmethod
    def _log_inbox(data: dict) -> None:
        """One line per inbox item the scan does not take, with why (company and title only, never the message)."""
        from jobapp.portals.naukri.invites import skip_reason

        items = (((data or {}).get("successResponse") or {}).get("inbox") or [])
        log.info("Naukri inbox: %d items", len(items))
        for item in items:
            if not isinstance(item, dict):
                continue
            reason = skip_reason(item)
            if reason is not None:
                details = item.get("jobDetails") or {}
                company = (item.get("companyDetails") or {}).get("companyName") or ""
                log.info("Naukri inbox item skipped (%s): %s | %s | pro=%s", reason, company,
                         details.get("jobTitle") or "", item.get("powerNvite"))

    async def discover_recommended(self) -> list[JobPosting]:
        """The jobs on Naukri's Recommended Jobs page, each tagged with its tab (found_via). Like a person:
        open the page, then click each tab header; the page makes its own recom-jobs requests and their
        responses are read. Nothing but the tab headers is ever clicked. A tab whose response is missing
        or unreadable is skipped; the first tab to list a job wins."""
        ctx = await self._browser.context(self.name)
        page = await open_page(ctx)
        found: dict[str, JobPosting] = {}
        read: set[str] = set()  # found_via keys read so far
        names: dict[str, str] = {}  # tab name -> found_via key, learned from the responses

        def take(key: str, data: dict) -> None:
            postings, _ = parse_search_response(data)
            for p in postings:
                found.setdefault(p.portal_job_id, replace(p, found_via=key))
            read.add(key)
            names.update(_cluster_keys(data))

        def check_login(status: int = 200) -> None:
            if _is_login_wall(status, page.url):
                raise PortalNeedsLogin("Naukri login required")

        try:
            # The first tab's response arrives while the page loads, so listen before navigating.
            first_read = False
            try:
                async with page.expect_response(_is_reco, timeout=TIMEOUT_MS) as info:
                    await page.goto(S.RECO_URL, wait_until="domcontentloaded")
                status, key, data = await _reco_body(await info.value)
                check_login(status)
                if status == 200 and data is not None:
                    take(key, data)
                    first_read = True
                else:
                    log.warning("Naukri recommended jobs: first tab unreadable (HTTP %s)", status)
            except PlaywrightTimeout:
                check_login()
                log.warning("Naukri recommended jobs: no response for the first tab")
            except PlaywrightError as exc:
                check_login()
                raise PortalError(f"navigation failed: {exc}") from exc

            tabs = page.locator(S.RECO_TAB)
            try:
                await tabs.first.wait_for(state="attached", timeout=TIMEOUT_MS)
                count = await tabs.count()
            except PlaywrightTimeout:
                count = 0
            if count == 0:
                check_login()
                await self._raise_if_challenge(page)
                log.warning("Naukri recommended jobs: no tabs found on the page")

            for i in range(count):
                tab = tabs.nth(i)
                try:
                    name = _tab_name(await tab.inner_text(timeout=CLICK_TIMEOUT_MS))
                except PlaywrightError:
                    name = ""
                known = names.get(name)
                if (i == 0 and first_read) or (known in read and known != S.RECO_OTHER):
                    continue  # already read: the active tab on load, or the same cluster again
                await asyncio.sleep(self._rng.uniform(*RECO_TAB_PAUSE_S))
                try:
                    async with page.expect_response(_is_reco, timeout=TIMEOUT_MS) as info:
                        await tab.click(timeout=CLICK_TIMEOUT_MS)
                    status, key, data = await _reco_body(await info.value)
                except PlaywrightError as exc:  # includes timeouts: no response for this tab
                    check_login()
                    await self._raise_if_challenge(page)  # a CAPTCHA / OTP over the page stops the portal
                    log.warning("Naukri recommended jobs: tab %r gave no response (%s); skipping it", name,
                                type(exc).__name__)
                    continue
                check_login(status)
                if status != 200 or data is None:
                    log.warning("Naukri recommended jobs: tab %r unreadable (HTTP %s); skipping it", name, status)
                    continue
                take(key, data)
        finally:
            await self._close(page)
        if not read:
            raise PortalError("no recommended-jobs response received")
        if time.monotonic() >= self._neo_next:
            for p in await self._read_neo(ctx):
                found.setdefault(p.portal_job_id, p)
        return list(found.values())

    async def _read_neo(self, ctx) -> list[JobPosting]:
        """Neo's suggested jobs, read from the JSON its page loads. When Neo has nothing new it offers the jobs
        missed in the last few days: that one button is pressed, once. Nothing else is clicked and no message is
        typed. A login wall or challenge stops the portal as elsewhere; any other failure is logged and skipped
        until the next scan."""
        page = await open_page(ctx)
        answers: asyncio.Queue = asyncio.Queue()
        page.on("response", lambda r: answers.put_nowait(r) if _is_neo(r) else None)

        async def answer(wanted) -> tuple[int, dict]:
            """The first reply `wanted` accepts, else the last one read. No reply at all is a TimeoutError."""
            status, message = 0, {}
            try:
                async with asyncio.timeout(TIMEOUT_MS / 1000):
                    while True:
                        response = await answers.get()
                        status = response.status
                        if status != 200:
                            return status, {}
                        message = _neo_message(json.loads(await response.text()))
                        if wanted(message):
                            break
            except TimeoutError:
                if not status:
                    raise
            return status, message

        try:
            missed = False
            try:
                await page.goto(S.NEO_URL, wait_until="domcontentloaded", timeout=TIMEOUT_MS)
                status, message = await answer(lambda m: _neo_has_jobs(m) or _neo_offers_missed(m))
                if status == 200 and not _neo_has_jobs(message) and _neo_offers_missed(message):
                    await asyncio.sleep(self._rng.uniform(*RECO_TAB_PAUSE_S))
                    await page.get_by_text(S.NEO_MISSED_BUTTON, exact=True).last.click(timeout=CLICK_TIMEOUT_MS)
                    missed = True
                    status, message = await answer(_neo_has_jobs)
            except (PlaywrightError, ValueError, TimeoutError) as exc:
                log.debug("Naukri Neo read failed: %s at %s", exc, page.url)
                if _is_login_wall(200, page.url):
                    raise PortalNeedsLogin("Naukri login required") from None
                await self._raise_if_challenge(page)
                log.warning("Naukri Neo: no jobs read (%s%s)", type(exc).__name__,
                            ", after asking for missed jobs" if missed else "")
                return []
            if _is_login_wall(status, page.url):
                raise PortalNeedsLogin("Naukri login required")
            if status != 200:
                log.warning("Naukri Neo: unreadable response (HTTP %s)", status)
                return []
            self._neo_next = time.monotonic() + NEO_INTERVAL_S
            source = "missed jobs" if missed else "new jobs"
            if not _neo_has_jobs(message):
                log.info("Naukri Neo: no job list (%s, step %s)", source, message.get("currentNode"))
                return []
            postings = parse_neo_response({"data": message})
            log.info("Naukri Neo: %s listed, %s jobs to check (%s)", len(message["data"]["jobList"]), len(postings), source)
            return [replace(p, found_via=S.NEO_FOUND_VIA) for p in postings]
        finally:
            await self._close(page)

    async def fetch_details(self, posting: JobPosting) -> JobDetail:
        if posting.invite is not None:
            # The inbox list already carries the whole recruiter message; its URL is not a job page.
            return JobDetail(description=posting.description, emails=extract_emails(posting.description),
                             complete=True)
        ctx = await self._browser.context(self.name)
        page = await open_page(ctx)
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

    async def apply(self, job: Job, bank: AnswerBank, *, takeover: TakeoverSession | None = None) -> ApplyResult:
        """Apply on the job page in the portal's own Chrome. Raises PortalNeedsLogin on a login wall
        or challenge; every other problem is a `failed` result with a reason and a screenshot.

        With a `takeover` session, a question the bank cannot answer (or a failure) hands the open page to
        the owner; "I'm done" re-reads it (a confirmation is applied; a stuck chatbot resumes once)."""
        self._takeover = takeover  # one apply at a time per portal (the lock): read by the submit guards
        ctx = await self._browser.context(self.name)
        page = await open_page(ctx)
        # Whenever the cookie banner covers a click, accept it first, then the click goes ahead.
        await page.add_locator_handler(page.locator(S.CONSENT_BANNER),
                                       lambda banner: banner.locator(S.CONSENT_ACCEPT).click())
        traffic = ApplyTraffic(job.portal_job_id)
        page.on("response", traffic.on_response)
        try:
            try:
                async with asyncio.timeout(APPLY_DEADLINE_SECONDS) as deadline:
                    if takeover is not None:
                        takeover.watch(deadline)
                    result = await self._apply_on(page, job, bank, traffic)
                    if result.outcome == "failed" and traffic.auth_failed():
                        raise PortalNeedsLogin("Naukri login required")
                    if takeover is not None:
                        chatbot = PlaywrightChatbotPage(page, traffic)

                        async def confirmed() -> bool:
                            return await chatbot.outcome() == "applied"

                        result = await drive(takeover, page, result, confirmed=confirmed,
                                             resume=lambda: run_chatbot(chatbot, bank, self._apply_delay))
            except PortalChallenge:
                if takeover is None:
                    raise
                # The owner solves it on the phone; we only check for a confirmation afterwards.
                chatbot = PlaywrightChatbotPage(page, traffic)

                async def solved() -> bool:
                    return await chatbot.outcome() == "applied"

                result = await drive(takeover, page, challenge_result(), confirmed=solved, resume=None)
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
            self._takeover = None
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
            if await page_says_closed(page):  # an expired job's link lands on a search list
                return ApplyResult("failed", reason=CLOSED_REASON, closed=True)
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
            if await page_says_closed(page):
                return ApplyResult("failed", reason=CLOSED_REASON, closed=True)
            return ApplyResult("failed", reason="Apply button not found")
        if state == "other":
            return ApplyResult("failed", reason=f"Apply button says '{text}'")

        if not _is_this_job(str(job.portal_job_id), page.url):  # re-checked on the live URL right before clicking
            return ApplyResult("failed", reason=NOT_THIS_JOB)
        async with submit_guard(self._takeover):  # the Apply click may be an instant apply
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
        async with submit_guard(self._takeover):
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
        async with submit_guard(self._takeover):  # the apply response says whether it went out
            responded = await _wait_for(lambda: traffic.apply_status is not None, TIMEOUT_MS)
        if not responded:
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
                raise PortalChallenge("Naukri challenge (CAPTCHA or OTP) needs the owner")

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

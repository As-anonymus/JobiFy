from __future__ import annotations

import asyncio
import logging
import os
import random
import re
import traceback
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Awaitable, Callable, Protocol
from urllib.parse import quote, urlparse

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeout
from sqlalchemy import or_, select

from jobapp.answers import norm
from jobapp import gmail, net
from jobapp import workday_accounts
from jobapp.browser import BrowserManager, open_page
from jobapp.config import Settings, get_settings
from jobapp.matching import ProfileSpec
from jobapp.resume_versions import resume_for
from jobapp.models import WorkdayCompany
from jobapp.takeover import TakeoverSession, drive, submit_guard
from jobapp.portals.base import ApplyResult, JobDetail, JobPosting, PortalError, PortalOffline
from jobapp.portals.closed import CLOSED_REASON
from jobapp.portals.naukri.chatbot import Delay, human_delay
from jobapp.portals.workday import accounts
from jobapp.portals.workday import selectors as S
from jobapp.portals.workday.apply_page import (
    ApplyPage, FlowError, PageState, PlaywrightApplyPage, is_submit_wording, job_page_url, requisition_of,
    same_requisition,
)
from jobapp.portals.workday.form import (FieldView, FillError, StepView, ask_fields, fill_step, reject_fields,
                                          require_fields)
from jobapp.portals.workday.parse import parse_detail, parse_jobs
from jobapp.portals.workday.urls import WorkdaySite, parse_careers_url
from jobapp.timeutil import now_utc

if TYPE_CHECKING:
    from jobapp.answers import AnswerBank, Question
    from jobapp.models import Job

log = logging.getLogger(__name__)

TIMEOUT_MS = 25_000
GAP_SECONDS = (60, 180)
CACHE_TTL = timedelta(minutes=10)
BACKOFF_BASE = timedelta(minutes=30)
BACKOFF_MAX = timedelta(hours=6)
LOAD_BUDGET = timedelta(minutes=10)  # per discover() call; the scan timeout is 25 min
DETAIL_GAP_SECONDS = (20, 40)
SWEEP_PER_SCAN = 5  # Review jobs checked for being closed, per scan
SWEEP_EVERY = timedelta(days=1)

# Apply (Task 7). The queue gives a job 300 s: the flow (page opening included) gets 270 s, then a
# failure screenshot, the page HTML and closing the page get 5 s each, so everything ends inside the queue's budget.
APPLY_DEADLINE_SECONDS = 270
SCREENSHOT_BUDGET_S = 5
HTML_BUDGET_S = 5  # round 3: the page's DOM is saved with failed / needs_answer results
# Round 4 (live Haleon): a step's container shows before its fields render. Before reading a form step,
# wait until it has formField wrappers, their count unchanged for FIELDS_STABLE_S, and no loading overlay.
FIELDS_TIMEOUT_S = 15.0
FIELDS_STABLE_S = 1.0
CLOSE_BUDGET_S = 5
POLL_SECONDS = 0.25
STATE_TIMEOUT_S = 25.0  # a page or form to show up after a navigation or click
NEXT_TIMEOUT_S = 20.0  # the next step to replace the current one after Save and Continue
PARSE_TIMEOUT_S = 45.0  # Autofill's Continue: the resume parse shows only as My Information (notes §3)
UPLOAD_TIMEOUT_S = 60.0  # "Successfully Uploaded!" after attaching the resume
UPLOAD_FINISH_TIMEOUT_S = 60.0  # round 10: an attached file still uploading when Next is due
UPLOAD_UNFINISHED = "The resume upload did not finish"
SUCCESS_TIMEOUT_S = 30.0  # Candidate Home's "Application Submitted" (or finalize 200) after Submit
SUBMIT_MARGIN_S = 15.0  # Submit only with SUCCESS_TIMEOUT_S + this left before the deadline
GMAIL_WAIT_S = 180.0  # find_verification_link's wait, shortened to fit the deadline
GMAIL_MARGIN_S = 15.0
VERIFY_SETTLE_S = 3.0  # after opening a verification link: time for an error to show
MAX_STEPS = 16  # form steps, and the passes a refused step takes
STALE_ERRORS_S = 3.0  # the last try's error panel may stay up for a moment after Save and Continue
VERIFY_LOOKBACK = timedelta(days=1)  # sign-in asks to verify: the mail may have come with the sign-up
# Sign-in refused: the account may have been made while Gmail was disconnected and never verified.
SIGNUP_LOOKBACK = timedelta(days=7)
NOT_THIS_JOB = "Page is not this job (redirected?)"
SUBMITTED_UNCONFIRMED = "Submitted but no confirmation seen"
# R25: Workday's (unobserved) wording when the email already has an account on the tenant.

def _refused(company: str) -> str:
    return f"Workday sign-in failed for {company}: {workday_accounts.SAVE_HINT}"


# "You need to reset your password due to an administrator request" also means the account is there.
ACCOUNT_EXISTS_RE = re.compile(r"already (?:exists|registered|in use|have an account)|account with this e-?mail|reset your password", re.I)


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
        page = await open_page(ctx)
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
                 pages: PageSource | None = None, settings: Settings | None = None,
                 apply_delay: Delay | None = None,
                 apply_page: Callable[[], Awaitable[ApplyPage]] | None = None,
                 verification_link: Callable[[str, datetime, float], Awaitable[str | None]] | None = None) -> None:
        self._browser = browser
        self._pages: PageSource = pages or BrowserPageSource(browser)
        self._settings = settings
        self._apply_delay = apply_delay or human_delay
        self._apply_page = apply_page
        self._verification_link = verification_link or self._gmail_verification_link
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
                    if await net.caused_by_drop(exc):  # no company is put on hold for a lost connection
                        raise PortalOffline(net.NO_INTERNET) from exc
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
        cap = await self._capture_job(posting.url, tenant, site)
        if cap.status != 200 or cap.body is None:
            raise PortalError(f"Workday detail unavailable (HTTP {cap.status})")
        try:
            return parse_detail(cap.body)
        except (AttributeError, TypeError) as exc:
            raise PortalError("Workday detail unreadable") from exc

    async def _capture_job(self, url: str, tenant: str, site: str) -> Captured:
        """Load one job page, paced per company; PortalError when the company is backed off or blocks."""
        parts = urlparse(url)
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
                cap = await self._pages.capture(url, path=f"/wday/cxs/{tenant}/{site}/job/", method="GET")
            finally:
                self._last_load = self._now()
                if cid is not None:
                    self._company_last_load[cid] = self._last_load
            if cap.status in (429, 403):
                if company is not None:
                    self._record_failure(company, CompanyFailure(f"detail HTTP {cap.status} (rate limited or blocked)"))
                    session.commit()
                raise PortalError(f"Workday detail blocked (HTTP {cap.status})")
        return cap

    async def sweep_closed(self, session, now: datetime) -> int:
        """Check up to SWEEP_PER_SCAN Review jobs on Workday, each at most once a day; a job page that
        answers 404/410 is closed. Anything else, or a block, leaves the job as it is."""
        from jobapp.models import Application, Job
        from jobapp.portals.closed import CLOSABLE_STATUSES, close_application

        apps = session.scalars(
            select(Application).join(Job, Application.job_id == Job.id)
            .where(Application.status.in_(CLOSABLE_STATUSES),
                   or_(Job.portal == "workday", Job.external_kind == "workday"),
                   or_(Job.link_checked_at.is_(None), Job.link_checked_at < now - SWEEP_EVERY))
            .order_by(Job.link_checked_at.is_(None).desc(), Job.link_checked_at, Application.id)
            .limit(SWEEP_PER_SCAN)).all()
        closed = 0
        for app in apps:
            url = app.job.url if app.job.portal == "workday" else app.job.external_url
            parts = urlparse(url or "")
            segs = [s for s in parts.path.split("/") if s]
            if "job" not in segs or segs.index("job") == 0 or not parts.hostname:
                app.job.link_checked_at = now  # unreadable: not picked again before tomorrow
                session.commit()
                continue
            site, tenant = segs[segs.index("job") - 1], parts.hostname.split(".")[0]
            try:
                await self._gap()  # the same spacing as discovery, across companies
                cap = await self._capture_job(url, tenant, site)
            except PortalError as exc:
                log.info("Workday closed-job check stopped: %s", exc)
                break
            if cap.status == 200 and cap.body is None:
                continue  # no answer seen (timeout): try again next scan
            app.job.link_checked_at = now
            session.refresh(app)  # the owner may have applied or skipped it during the load
            if cap.status in (404, 410) and app.status in CLOSABLE_STATUSES:
                close_application(session, app, now, "workday")
                closed += 1
            session.commit()  # before the next load: its own session may write the company's backoff
        return closed

    # --- Apply ---

    def _resume_for(self, job: Job, settings: Settings) -> Path | None:
        if not settings.resume_path:
            return None
        if self._session_factory is None:
            return Path(settings.resume_path)
        with self._session_factory() as session:
            return resume_for(session, getattr(job, "id", None), settings)

    def account_state(self, tenant: str) -> str | None:
        if self._session_factory is None:
            return None
        with self._session_factory() as session:
            return workday_accounts.state(session, tenant)

    def note_account(self, tenant: str, value: str) -> None:
        if self._session_factory is None or self.account_state(tenant) == value:
            return
        with self._session_factory() as session:
            workday_accounts.note(session, tenant, value)
            session.commit()

    async def apply(self, job: Job, bank: AnswerBank, *, takeover: TakeoverSession | None = None) -> ApplyResult:
        """Apply on the job's Workday site in the portal's own Chrome: sign in (or create the account),
        Autofill with Resume, fill each step from the bank, and Submit on the Review step only.

        Never raises PortalNeedsLogin: a CAPTCHA or sign-in problem belongs to one tenant, not to
        Workday as a whole. Every problem is a `failed` result with a reason and a screenshot.

        With a `takeover` session, the step it cannot complete (a question, a CAPTCHA, any failure before
        Submit) hands the open page to the owner; "I'm done" re-reads it (see takeover.drive)."""
        settings = self._settings or get_settings()
        resume = self._resume_for(job, settings)
        if resume is None or not resume.is_file() or not os.access(resume, os.R_OK):
            return ApplyResult("failed", reason=f"Resume file not found: {settings.resume_path}")
        url = job_page_url((job.url if job.portal == "workday" else job.external_url) or "")
        try:
            site = parse_careers_url(url)
        except ValueError:
            return ApplyResult("failed", reason=f"Not a Workday job URL: {url}")
        if takeover is None and self.account_state(site.tenant) == workday_accounts.REFUSED:
            # Not even opened: one refused password must not fail job after job, or lock the account.
            return ApplyResult("failed", reason=_refused(job.company))
        run = _ApplyRun(self, job, bank, site, url, resume, settings.owner_email)
        deadline: asyncio.Timeout | None = None
        try:
            try:
                async with asyncio.timeout(APPLY_DEADLINE_SECONDS) as deadline:
                    run.deadline = asyncio.get_running_loop().time() + APPLY_DEADLINE_SECONDS
                    run.takeover = takeover
                    if takeover is not None:
                        takeover.watch(deadline)
                        takeover.after_handover(lambda spent: setattr(run, "deadline", run.deadline + spent))
                    run.page = await self._open_apply_page()  # inside the deadline
                    result = await run.go()
                    raw = getattr(run.page, "raw", None)
                    if takeover is not None and raw is not None and not run.submitted:
                        result = await drive(takeover, raw, run.finish(result), confirmed=run.takeover_confirmed,
                                             resume=run.takeover_resume)
            except TimeoutError as e:
                if run.submitted:
                    result = ApplyResult("failed", reason=SUBMITTED_UNCONFIRMED)
                elif deadline is not None and deadline.expired():
                    result = ApplyResult("failed", reason=f"Apply took longer than {APPLY_DEADLINE_SECONDS:g} s")
                else:  # some inner wait, not our deadline
                    result = self._unexpected(run, job, e)
            except FlowError as e:
                result = ApplyResult("failed", reason=SUBMITTED_UNCONFIRMED if run.submitted else str(e))
            except Exception as e:
                result = (ApplyResult("failed", reason=SUBMITTED_UNCONFIRMED) if run.submitted
                          else self._unexpected(run, job, e))
            result = run.finish(result)
            if result.outcome == "failed" and result.screenshot is None and run.page is not None:
                try:
                    shot = await asyncio.wait_for(run.page.screenshot(), SCREENSHOT_BUDGET_S)
                except Exception:
                    shot = None
                result = replace(result, screenshot=shot)
            if result.outcome != "applied" and run.page is not None:
                try:
                    html = await asyncio.wait_for(run.page.page_html(), HTML_BUDGET_S)
                except Exception:
                    html = None
                result = replace(result, page_html=run.scrub(html) if html else None)
            log.info("Workday apply for %s: %s %s", job.company, result.outcome, result.reason)
            return result
        finally:
            if run.page is not None:
                try:
                    await asyncio.wait_for(run.page.close(), CLOSE_BUDGET_S)
                except Exception:
                    log.debug("closing the Workday apply page failed")

    @staticmethod
    def _unexpected(run: _ApplyRun, job: Job, e: BaseException) -> ApplyResult:
        reason = run.scrub(f"Unexpected error: {str(e) or type(e).__name__}")
        # No exc_info: an exception message could hold what was typed. Frames only.
        log.warning("Workday apply for %s failed: %s\n%s", job.company, reason,
                    "".join(traceback.format_tb(e.__traceback__)))
        return ApplyResult("failed", reason=reason)

    async def _open_apply_page(self) -> ApplyPage:
        if self._apply_page is not None:
            return await self._apply_page()
        ctx = await self._browser.context(self.name)
        return PlaywrightApplyPage(await open_page(ctx))

    async def _gmail_verification_link(self, host: str, since: datetime, timeout_s: float) -> str | None:
        import httpx

        async with httpx.AsyncClient(timeout=30) as http:
            client = gmail.build_gmail_client(self._settings or get_settings(), http)
            return await gmail.find_verification_link(client, host, since, timeout_s=timeout_s)


_REQUIRED_ERROR = re.compile(r"The field (.+?) is required and must have a value", re.I)


_CHECK_FIELD = re.compile(r"Check the field (.+?)(?= Check the field |$)")


@dataclass(frozen=True)
class _Refused:
    """Save and Continue kept the step: required fields it left empty (B2), and values Workday did not accept
    (often its own reading of the resume), each with Workday's message."""
    required: tuple[str, ...]
    rejected: tuple[tuple[str, str], ...]
    ids: tuple[str, ...]  # the fields the page marks invalid
    text: str  # the whole panel, for a reason

    @property
    def keys(self) -> set[tuple[str, str]]:
        return {("required", norm(n)) for n in self.required} | {("rejected", norm(n)) for n, _ in self.rejected}

    @property
    def labels(self) -> list[str]:
        return [*self.required, *(n for n, _ in self.rejected)]


def _refused_by(st: PageState) -> _Refused | None:
    """What the error panel is about, or None when it names no field."""
    required = tuple(_required_names(st.field_errors))
    named = {norm(n) for n in required}
    items = [(label, message) for label, message in st.errors if not _REQUIRED_ERROR.search(message)]
    if not items and not st.errors:
        items = [(m.strip(), "") for m in _CHECK_FIELD.findall(st.field_errors)]
    rejected = tuple(dict.fromkeys((label, message) for label, message in items if norm(label) not in named))
    return _Refused(required, rejected, st.invalid_ids, st.field_errors) if required or rejected else None


def _required_names(errors: str) -> list[str]:
    """Field names from Workday's "The field X is required and must have a value" errors, deduplicated."""
    return list(dict.fromkeys(n.strip() for n in _REQUIRED_ERROR.findall(errors or "") if n.strip()))


class _ConsentDriver:
    """fill_step's driver for the Create Account form: its one field is the privacy checkbox."""

    def __init__(self, page: ApplyPage) -> None:
        self._page = page

    async def check(self, field: FieldView) -> None:
        await self._page.tick_consent()

    async def _only_checkbox(self, *_a) -> None:
        raise FillError("Create Account has only the privacy checkbox to fill")

    type_text = clear_text = choose_option = choose_prompt = set_date = remove_pill = attach_file = _only_checkbox

    async def prompt_options(self, field: FieldView, search: str) -> tuple[str, ...]:
        raise FillError("Create Account has only the privacy checkbox to fill")


class _ApplyRun:
    """One apply: the flow's decisions over an ApplyPage. Methods return an ApplyResult to stop."""

    def __init__(self, adapter: WorkdayAdapter, job: Job, bank: AnswerBank, site: WorkdaySite,
                 url: str, resume: Path, email: str) -> None:
        self.ad, self.job, self.bank, self.site = adapter, job, bank, site
        self.page: ApplyPage | None = None
        self.takeover: TakeoverSession | None = None
        self.deadline = float("inf")  # loop time
        self.submitted = False  # Submit was (about to be) clicked: every later failure says so
        self.url, self.resume, self.email = url, resume, email
        self.company = job.company
        self.used: list[int] = []
        self._password: str | None = None

    # --- results ---

    def scrub(self, text: str) -> str:
        return text.replace(self._password, "[password]") if self._password else text

    def finish(self, r: ApplyResult) -> ApplyResult:
        used = tuple(dict.fromkeys([*self.used, *r.used_entry_ids]))
        return replace(r, reason=self.scrub(r.reason), used_entry_ids=used)

    def _fail(self, reason: str) -> ApplyResult:
        return ApplyResult("failed", reason=reason)

    async def _closed(self) -> ApplyResult | None:
        """A: the job page says the job is gone, so it is skipped (never retried), not failed."""
        says = getattr(self.page, "says_closed", None)
        if says is not None and await says():
            return ApplyResult("failed", reason=CLOSED_REASON, closed=True)
        return None

    async def takeover_confirmed(self) -> bool:
        """After a take-over: the page shows Workday's confirmation."""
        return bool((await self.page.state()).success)

    async def takeover_resume(self) -> ApplyResult:
        """After a take-over: the normal loop from whatever step the page is on now."""
        return self.finish(await self._steps(await self.page.state()))

    def _captcha(self) -> ApplyResult:
        return self._fail(f"CAPTCHA on {self.company} \u2014 apply manually")

    def remaining(self) -> float:
        return self.deadline - asyncio.get_running_loop().time()

    def _use(self, ids) -> None:
        self.used.extend(i for i in ids if i not in self.used)

    async def _until(self, ok: Callable[[PageState], object], timeout_s: float) -> PageState:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_s
        while True:
            st = await self.page.state()
            if ok(st) or loop.time() >= deadline:
                return st
            await asyncio.sleep(POLL_SECONDS)

    # --- flow ---

    async def go(self) -> ApplyResult:
        verified = False
        while True:
            st = await self._start()
            if isinstance(st, ApplyResult):
                return st
            if not st.container:  # not signed in yet
                st = await self._authenticate(st, verified)
                if isinstance(st, ApplyResult):
                    return st
                if st is _VERIFIED:
                    verified = True
                    continue  # open the job again, now as a verified account
            return await self._steps(st)

    def _problem(self, st: PageState) -> ApplyResult | None:
        """A page that ends the apply after Apply was clicked (R21, R24, CAPTCHA)."""
        if st.captcha:
            return self._captcha()
        if st.page_error:
            return self._fail(st.page_error)
        if st.applied_marker and not st.apply_button:
            return ApplyResult("applied", reason="Already applied on Workday")
        if st.field_errors and not st.auth and not st.container:
            return self._fail(st.field_errors)
        return None

    async def _start(self) -> PageState | ApplyResult:
        """Job page → Apply (or Continue Application on a saved draft) → Autofill with Resume. Returns the
        sign-in form or the step the application is at (a draft may resume at any step)."""
        log.info("Workday apply for %s: opening the job page", self.company)
        await self.page.goto(self.url)
        st = await self._until(lambda s: s.captcha or s.applied_marker or s.apply_button or s.page_error,
                               STATE_TIMEOUT_S)
        if st.captcha:
            return self._captcha()
        if not (st.requisition or st.apply_button or st.applied_marker):
            return await self._closed() or self._fail(st.page_error or "Job page didn't load")
        expected = {r for r in (requisition_of(self.url),) if r}
        if self.job.portal == "workday" and ":" in (self.job.portal_job_id or ""):
            expected.add(self.job.portal_job_id.split(":", 1)[1].lower())
        if not expected:
            log.info("Workday apply for %s: no requisition id in the job URL; not checked", self.company)
        elif not same_requisition(expected, st.requisition or requisition_of(st.url)):
            return self._fail(NOT_THIS_JOB)
        if st.applied_marker and not st.apply_button:  # R24
            return ApplyResult("applied", reason="Already applied on Workday")
        if not st.apply_button:
            return await self._closed() or self._fail(st.page_error or "Apply button not found")
        draft = st.draft
        if draft:  # round 6: a saved draft; Workday resumes it at whatever step it reached
            log.info("Workday apply for %s: continuing the saved application", self.company)
        await self.page.click_apply()
        st = await self._until(lambda s: s.popup or s.auth or s.container or s.verify or s.resume_dialog
                               or self._problem(s), STATE_TIMEOUT_S)
        if problem := self._problem(st):
            return problem
        if st.resume_dialog and not (st.auth or st.container):  # unobserved
            # Round 7: Continue only on a draft, and only when the dialog is about the saved application;
            # any other dialog (a notice, terms) is never accepted (R17).
            if not (draft and st.dialog_draft):
                return self._fail(f"{self.company} showed a dialog: '{st.dialog_text}' \u2014 not continued")
            await self.page.continue_draft()
            st = await self._until(lambda s: s.popup or s.auth or s.container or s.verify or self._problem(s),
                                   STATE_TIMEOUT_S)
            if problem := self._problem(st):
                return problem
        if st.popup and not (st.auth or st.container):
            if not st.autofill_link:
                return self._fail(f"Autofill with Resume is not offered on {self.company}")
            await self.page.choose_autofill()
            st = await self._until(lambda s: s.auth or s.container or s.verify or self._problem(s), STATE_TIMEOUT_S)
            if problem := self._problem(st):
                return problem
        if st.container or st.auth or st.verify:
            return st
        return self._fail(f"Unrecognised Workday page after Apply on {self.company}")

    async def _authenticate(self, st: PageState, verified: bool) -> PageState | ApplyResult | object:
        tenant = self.site.tenant
        if st.verify and not st.auth:
            now = self.ad._now()
            return await self._verify(now, verified, fallback=now - VERIFY_LOOKBACK)
        if self.ad.account_state(tenant) == workday_accounts.REFUSED:  # a take-over: the owner signs in by hand
            return self._fail(_refused(self.company))
        if accounts.has_password(tenant):
            st = await self._open_form(st, "sign_in")
            if st.container:
                return st
            if st.auth != "sign_in":
                return self._fail(f"Workday Sign In form not found for {self.company}")
            self._password = accounts.get_or_create_password(tenant)[0]
            log.info("Workday apply for %s: signing in", self.company)
            before = await self.page.state()
            clicked = self.ad._now()
            await self.page.sign_in(self.email, self._password)
            st = await self._after_auth_click(before)
            if st.captcha:
                return self._captcha()
            if st.container:
                self.ad.note_account(tenant, workday_accounts.OK)
                return st
            if st.verify:  # R22: "verify your account" on sign-in → Gmail, newest mail first
                return await self._verify(clicked, verified, fallback=clicked - VERIFY_LOOKBACK)
            if st.page_error:  # R21
                return self._fail(st.page_error)
            # R22: an error, or no way forward: never fall back to Create Account. Workday refuses an
            # account whose email was never verified as "wrong email or password": an unused sign-up
            # mail from the last week opens it, and the job is opened again (once: `verified`).
            if not verified:
                found = await self._verify(clicked - SIGNUP_LOOKBACK, verified, wait_s=0, quiet=True)
                if found is not None:
                    return found
            if st.auth_error:
                self.ad.note_account(tenant, workday_accounts.REFUSED)
            return self._fail(f"Workday sign-in failed for {self.company}"
                              + (f": {st.auth_error}" if st.auth_error else ""))

        st = await self._open_form(st, "create_account")
        if st.container:
            return st
        if st.auth != "create_account":
            return self._fail(f"Workday Create Account form not found for {self.company}")
        # The privacy consent is asked (R17) before any password exists.
        if st.consent_label:
            box = FieldView(S.CREATE_ACCOUNT_CHECKBOX_ID, st.consent_label, "checkbox", (), True, "")
            step = StepView("Create Account", (box,), False, st.consent_intro, self.company)
            outcome = await fill_step(_ConsentDriver(self.page), step, self.bank, self.ad._apply_delay,
                                      company=self.company)
            self._use(outcome.filled)
            if outcome.unsupported:
                return self._fail(outcome.unsupported)
            if outcome.unknown:
                return ApplyResult("needs_answer", questions=outcome.unknown)
        self._password, created = accounts.get_or_create_password(tenant)
        log.info("Workday apply for %s: creating the account", self.company)
        before = await self.page.state()
        clicked = self.ad._now()
        self.ad.note_account(tenant, workday_accounts.UNCONFIRMED)  # until a sign-in with it works
        await self.page.create_account(self.email, self._password)
        st = await self._after_auth_click(before)
        if st.captcha:
            return self._captcha()
        if st.container:  # signed in straight away (Expedia, notes §2)
            self.ad.note_account(tenant, workday_accounts.OK)
            return st
        if st.verify:
            return await self._verify(clicked, verified)
        if st.auth_error:
            # R25: Workday refused the account, so a password made by this run is useless: forget it.
            if created:
                accounts.delete_password(tenant)
            if ACCOUNT_EXISTS_RE.search(st.auth_error):
                self.ad.note_account(tenant, workday_accounts.REFUSED)
                return self._fail(f"An account for the owner's email already exists on {self.company} "
                                  f"\u2014 {workday_accounts.SAVE_HINT}")
            return self._fail(f"Workday account creation failed for {self.company}: {st.auth_error}")
        return self._fail(st.page_error or f"Workday account creation did not finish for {self.company}")

    async def _open_form(self, st: PageState, want: str) -> PageState:
        """Get to the email Sign In or Create Account form. A sign-in chooser (Haleon: Apple / Google /
        LinkedIn, then "Sign in with email") is passed by choosing email, never a social account."""
        for _ in range(3):
            if st.auth == want or st.container:
                return st
            if st.auth == "chooser":
                await self.page.choose_email_sign_in()
            elif want == "sign_in":
                await self.page.show_sign_in()
            else:
                await self.page.show_create_account()
            prev = st.auth
            st = await self._until(lambda s: s.container or (s.auth and s.auth != prev), STATE_TIMEOUT_S)
        return st

    async def _after_auth_click(self, before: PageState) -> PageState:
        """What Sign In / Create Account led to. A verify message counts only once the sign-in form
        changed from `before` (the click took effect). Should the job page's mode popup come back
        (unobserved), Autofill with Resume is chosen again."""
        def verify(s: PageState) -> bool:
            return s.verify and (s.url, s.auth, s.auth_error, s.verify, s.title) != \
                (before.url, before.auth, before.auth_error, before.verify, before.title)

        def done(s: PageState):
            return s.container or verify(s) or s.auth_error or s.captcha or s.page_error or s.popup
        st = await self._until(done, STATE_TIMEOUT_S)
        if st.popup and st.autofill_link and not (st.container or st.auth_error or verify(st)):
            await self.page.choose_autofill()
            st = await self._until(done, STATE_TIMEOUT_S)
        return replace(st, verify=verify(st))

    async def _verify(self, since: datetime, verified: bool, fallback: datetime | None = None,
                      wait_s: float | None = None, quiet: bool = False) -> ApplyResult | object | None:
        """Open this tenant's verification link from Gmail. Mail since `since` is waited for (the
        wait shortened to fit the deadline); `fallback` is then searched once (an older sign-up mail).
        `quiet`: no Gmail or no mail returns None instead of failing (the caller has its own message)."""
        if verified:
            return self._fail(f"Workday still asks to verify the email for {self.company}")
        log.info("Workday apply for %s: looking for the verification email", self.company)
        wait = max(0.0, min(GMAIL_WAIT_S, self.remaining() - GMAIL_MARGIN_S)) if wait_s is None else wait_s
        try:
            link = await self.ad._verification_link(self.site.host, since, wait)
            if not link and fallback is not None:
                link = await self.ad._verification_link(self.site.host, fallback, 0)
        except gmail.GmailNotConnected:
            if quiet:
                return None
            return self._fail(f"Connect Gmail in More \u2192 Connections to finish {self.company} sign-up")
        if not link:
            if quiet:
                return None
            return self._fail(f"Verify your email for {self.company}: no Workday email within 3 min")
        await self.page.goto(link)  # same context: the session that signed up
        st = await self._until(lambda s: s.field_errors or s.page_error or s.auth_error, VERIFY_SETTLE_S)
        landed = (urlparse(st.url).hostname or "").lower() == self.site.host
        if not landed or st.field_errors or st.page_error or st.auth_error:
            return self._fail(f"Verification link didn't work for {self.company}")
        return _VERIFIED

    async def _steps(self, st: PageState) -> ApplyResult:
        st = await self._until(_ready, STATE_TIMEOUT_S)
        if st.container == S.AUTOFILL_PAGE_ID:
            if st.upload_done and st.upload_name != self.resume.name:  # a draft from an earlier try
                return self._fail("Workday has a different resume attached \u2014 remove it and retry")
            if not st.upload_done:
                log.info("Workday apply for %s: uploading the resume", self.company)
                await self.page.upload_resume(str(self.resume))
                st = await self._until(lambda s: s.upload_done or s.field_errors, UPLOAD_TIMEOUT_S)
                if not st.upload_done:
                    return self._fail(st.field_errors or "Resume upload did not finish")
            if stop := await self._next(st, PARSE_TIMEOUT_S):
                return stop
        reread: set[str] = set()  # steps already read again after a tick (once each)
        tried: dict[str, set] = {}  # step → what Save and Continue refused and was filled again (once each)
        refused: _Refused | None = None  # what the last Save and Continue refused, to put right on this pass
        for _ in range(MAX_STEPS):
            st = await self._until(_ready, STATE_TIMEOUT_S)
            if st.captcha:
                return self._captcha()
            if st.page_error:
                return self._fail(st.page_error)
            if not st.container:
                return self._fail(f"Unrecognised Workday page in the {self.company} application")
            form_step = st.container != S.REVIEW_PAGE_ID  # round 7: by container only
            if form_step:
                st, settled = await self._fields_rendered(st)
                if not settled and (st.loading or st.field_count):  # still loading or still changing
                    return self._fail(f"{self.company}: the {st.title or 'current'} step did not finish loading")
                if not st.field_count:  # never Next on a form step that showed nothing
                    return self._fail(f"{self.company}: the {st.title or 'current'} step showed no fields")
            if stop := self._other_resume(st):  # round 7: a resumed draft may carry another file
                return stop
            try:
                step = await self.page.read_step(self.company)
            except FillError as e:
                return self._fail(str(e))
            if step.is_review or st.container == S.REVIEW_PAGE_ID:
                return await self._submit(st, step)
            if form_step and not step.fields:  # rendered, but read_step missed them (round 3)
                return self._fail(f"Could not read the fields on '{step.title or st.title}'; not continued")
            if refused is not None:
                again, refused = refused, None
                if again.keys <= tried.get(st.container, set()):  # filled again and still refused: the owner's turn
                    return self._ask_refused(step, again)
                tried.setdefault(st.container, set()).update(again.keys)
                step, found = require_fields(step, again.required)
                step, bad = reject_fields(step, [n for n, _ in again.rejected], again.ids)
                if not found and not bad:  # not among the fields read: nothing to fill or ask
                    return self._ask_refused(step, again)
            outcome = await self.page.fill_step(step, self.bank, self.ad._apply_delay, self.company,
                                                self.site.tenant, resume=str(self.resume))
            self._use(outcome.filled)
            if outcome.unsupported:
                return self._fail(outcome.unsupported)
            if outcome.unknown:
                return ApplyResult("needs_answer", questions=outcome.unknown)
            if outcome.reread:  # round 11: the tick removed To: render-wait, read and fill the step again
                if st.container in reread:
                    return self._fail(f"The {step.title or st.title} step kept changing after it was filled")
                reread.add(st.container)
                continue
            stop = await self._next(st, NEXT_TIMEOUT_S, refusable=True)
            if isinstance(stop, _Refused):  # fill (or ask) those fields, then Save and Continue again
                refused = stop
                continue
            if stop:
                return stop
        return self._fail(f"More than {MAX_STEPS} application steps on {self.company}")

    def _ask_refused(self, step: StepView, refused: _Refused) -> ApplyResult:
        """Ask about the refused fields only, with Workday's own message; a failure when none is on the step."""
        _, fields = reject_fields(step, refused.labels, refused.ids)
        if not fields:
            return self._fail(f"{self.company} needs: {', '.join(refused.required)}" if refused.required else refused.text)
        why = "; ".join(f"'{label}': {message}" if message else f"'{label}'" for label, message in refused.rejected)
        reason = f"Workday did not accept {why}" if why else f"Workday still asks for: {', '.join(refused.required)}"
        return ApplyResult("needs_answer", questions=ask_fields(step, fields, self.bank, self.company), reason=reason)

    def _other_resume(self, st: PageState) -> ApplyResult | None:
        """Every file the step shows must be the owner's resume. On Review, no name shown is logged."""
        if any(name != self.resume.name for name in st.file_names):
            return self._fail("Workday has a different resume attached \u2014 remove it and retry")
        if st.container == S.REVIEW_PAGE_ID and not st.file_names:
            log.info("Workday apply for %s: no resume name on Review; submitting", self.company)
        return None

    async def _fields_rendered(self, st: PageState) -> tuple[PageState, bool]:
        """(state, settled): the state once the step's fields have rendered and settled, or the last state
        seen at the deadline with settled False."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + FIELDS_TIMEOUT_S
        seen, since = None, loop.time()
        while True:
            now = loop.time()
            key = (st.container, st.field_count)
            if key != seen or st.loading:
                seen, since = key, now
            elif st.field_count and now - since >= FIELDS_STABLE_S:
                return st, True
            if now >= deadline:
                return st, False
            await asyncio.sleep(POLL_SECONDS)
            st = await self.page.state()

    async def _next(self, st: PageState, timeout_s: float, refusable: bool = False) -> ApplyResult | _Refused | None:
        """Save and Continue, then wait for the next step's container (the heading changes first).
        `refusable`: errors about fields come back as _Refused (the step is read and filled again) rather
        than as a failure."""
        if is_submit_wording(st.next_text):  # R20
            return self._fail(f"Workday shows Submit on '{st.title}', which is not the Review step; not submitted")
        if stop := await self._uploads_finished():
            return stop
        before, old = st.container, (await self.page.state()).field_errors
        await self.page.click_next()
        clock = asyncio.get_running_loop().time
        fresh = clock() + STALE_ERRORS_S
        after = await self._until(
            lambda s: (_ready(s) and s.container != before) or s.page_error
            or (s.field_errors and not s.loading and (s.field_errors != old or clock() >= fresh)), timeout_s)
        if _ready(after) and after.container != before:
            return None
        if refusable and (what := _refused_by(after)) is not None:
            log.info("Workday apply for %s: %d field(s) refused on '%s'; putting them right", self.company,
                     len(what.labels), st.title)
            return what
        if names := _required_names(after.field_errors):  # round 3: "<company> needs: X, Y"
            return self._fail(f"{self.company} needs: {', '.join(names)}")
        return self._fail(after.field_errors or after.page_error or f"Workday did not move past '{st.title}'")

    async def _uploads_finished(self) -> ApplyResult | None:
        """Round 10 (live Haleon): Next while a file still uploads loses it ("Upload a file … is required").
        Wait, bounded by UPLOAD_FINISH_TIMEOUT_S and the run's deadline, until no attached file is loading."""
        st = await self._until(lambda s: not s.uploading or s.upload_error,
                               max(0.0, min(UPLOAD_FINISH_TIMEOUT_S, self.remaining())))
        if st.upload_error:
            return self._fail(f"The resume upload failed: {st.upload_error}")
        if st.uploading:
            return self._fail(UPLOAD_UNFINISHED)
        return None

    async def _submit(self, st: PageState, step: StepView) -> ApplyResult:
        # R20: Submit only when read_step says Review AND the page is the Review step.
        if not (step.is_review and step.title.strip().lower() == S.REVIEW_TITLE.lower()
                and st.container == S.REVIEW_PAGE_ID and st.next_text.strip().lower() == S.SUBMIT_TEXT.lower()):
            return self._fail(f"Review step not recognised ('{step.title}'); not submitted")
        if self.remaining() < SUCCESS_TIMEOUT_S + SUBMIT_MARGIN_S:
            return self._fail("Not submitted: ran out of time on the Review step")
        log.info("Workday apply for %s: submitting", self.company)
        self.submitted = True  # from here on every failure is "Submitted but no confirmation seen"
        async with submit_guard(self.takeover):  # an owner's Cancel waits for the confirmation
            await self.page.click_submit()
            after = await self._until(lambda s: s.success, SUCCESS_TIMEOUT_S)
        if after.success:
            return ApplyResult("applied")
        errors = after.field_errors or after.page_error
        return self._fail(SUBMITTED_UNCONFIRMED + (f": {errors}" if errors else ""))


_VERIFIED = object()  # _authenticate: the email was verified; open the job again


def _ready(s: PageState) -> bool:
    return bool(s.container) and not s.loading and s.next_enabled

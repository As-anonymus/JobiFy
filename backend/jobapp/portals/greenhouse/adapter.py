"""Greenhouse: jobs from the public Job Board API (no browser, no login) and the apply robot."""
from __future__ import annotations

import asyncio
import html
import logging
import os
import random
import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Awaitable, Callable

import httpx
from sqlalchemy import select

from jobapp import gmail, net
from jobapp.config import Settings, get_settings
from jobapp.matching import ProfileSpec
from jobapp.models import GreenhouseCompany
from jobapp.portals.base import ApplyResult, JobDetail, JobPosting, PortalError, PortalOffline
from jobapp.portals.greenhouse import form
from jobapp.portals.greenhouse.plan import EducationLists, plan_answers, saved_school
from jobapp.portals.greenhouse.urls import GreenhouseJob, api_base, embed_url, job_page_url, parse_job_url
from jobapp.portals.text import strip_html
from jobapp.resume_versions import resume_for
from jobapp.timeutil import now_utc

if TYPE_CHECKING:
    from playwright.async_api import Page

    from jobapp.answers import AnswerBank
    from jobapp.models import Job
    from jobapp.takeover import TakeoverSession

log = logging.getLogger(__name__)

BOARD_INTERVAL = timedelta(hours=6)
BACKOFF_BASE = timedelta(minutes=30)
BACKOFF_MAX = timedelta(hours=6)
GAP_SECONDS = (2.0, 5.0)
NOT_A_BOARD = "Not a Greenhouse board"
TIMEOUT = 30.0
APPLY_DEADLINE_SECONDS = 270  # inside the apply queue's 300 s budget, so the robot reports first
CODE_WAIT_SECONDS = 180.0
PAGE_BUDGET_S = 10.0
SUBMITTED_UNCONFIRMED = "Submitted but no confirmation seen"
JOB_CLOSED = "Job closed on Greenhouse"


class BoardFailure(Exception):
    def __init__(self, reason: str, *, network: bool = False) -> None:
        super().__init__(reason)
        self.network = network  # no answer at all: the board, or this computer's connection


def _when(*values: str | None) -> datetime | None:
    for v in values:
        if v:
            try:
                d = datetime.fromisoformat(v.replace("Z", "+00:00"))
            except ValueError:
                continue
            return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    return None


def to_postings(board: GreenhouseCompany, body: dict) -> list[JobPosting]:
    out = []
    for item in body.get("jobs") or []:
        job_id, title = str(item.get("id") or ""), (item.get("title") or "").strip()
        if not job_id.isdigit() or not title:
            continue
        url = job_page_url(GreenhouseJob(board.token, job_id, board.api_host))
        out.append(JobPosting(
            portal="greenhouse", portal_job_id=f"{board.token}:{job_id}", title=title,
            company=(item.get("company_name") or board.name or board.token).strip(), url=url,
            posted_at=_when(item.get("first_published"), item.get("updated_at")),
            location_text=((item.get("location") or {}).get("name") or "").strip(),
            description=strip_html(html.unescape(item.get("content") or "")), external_url=url))
    return out


@dataclass
class _Run:
    job: Job
    gh: GreenhouseJob
    fills: tuple
    used: list[int]
    names: tuple[str, ...]
    page: Page | None = None
    submitted: bool = False


class GreenhouseAdapter:
    name = "greenhouse"
    details_inline = True  # the board list carries the description

    def __init__(self, session_factory, *, http: httpx.AsyncClient | None = None, settings: Settings | None = None,
                 browser=None, now: Callable[[], datetime] = now_utc,
                 sleep: Callable[[float], Awaitable] = asyncio.sleep, rng: random.Random | None = None,
                 open_apply_page: Callable[[], Awaitable[Page]] | None = None,
                 security_code: Callable[[tuple[str, ...], datetime, float], Awaitable[str | None]] | None = None) -> None:
        self._session_factory = session_factory
        self._http = http
        self._settings = settings
        self._browser = browser
        self._open_apply_page = open_apply_page or self._browser_page
        self._security_code = security_code or self._gmail_code
        self._now = now
        self._sleep = sleep
        self._rng = rng or random.Random()
        self._postings: dict[int, list[JobPosting]] = {}  # last good list per board, for later profiles
        # per board token: (when fetched, every job id listed), for the sweep of the scan that fetched it
        self._fresh: dict[str, tuple[datetime, set[str]]] = {}
        self._listed: set[str] = set()

    def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=TIMEOUT)
        return self._http

    async def _load(self, board: GreenhouseCompany) -> list[JobPosting]:
        try:
            r = await self._client().get(f"{api_base(board.token, board.api_host)}/jobs", params={"content": "true"})
        except httpx.HTTPError as exc:
            raise BoardFailure(f"network error ({type(exc).__name__})", network=True) from exc
        if r.status_code == 404:
            raise BoardFailure(NOT_A_BOARD)
        if r.status_code != 200:
            raise BoardFailure(f"HTTP {r.status_code}")
        try:
            body = r.json()
            self._listed = {str(i.get("id")) for i in body.get("jobs") or []
                            if isinstance(i, dict) and i.get("id") is not None}
            return to_postings(board, body)
        except (ValueError, AttributeError, TypeError) as exc:
            raise BoardFailure(f"unreadable jobs list ({type(exc).__name__})") from exc

    async def discover(self, profile: ProfileSpec) -> list[JobPosting]:
        started = self._now()
        attempted = failures = 0
        with self._session_factory() as session:
            boards = list(session.scalars(select(GreenhouseCompany).where(GreenhouseCompany.enabled.is_(True))
                                          .order_by(GreenhouseCompany.id)))
            due = [b for b in boards if b.next_scan_at is None or b.next_scan_at <= started]
            for board in due:
                if attempted:
                    await self._sleep(self._rng.uniform(*GAP_SECONDS))
                attempted += 1
                try:
                    self._postings[board.id] = await self._load(board)
                    if self._listed:  # an empty list proves nothing about the board's jobs
                        self._fresh[board.token.lower()] = (self._now(), set(self._listed))
                except BoardFailure as exc:
                    if exc.network and await net.caused_by_drop(exc):  # no board is put on hold for a lost connection
                        raise PortalOffline(net.NO_INTERNET) from exc
                    failures += 1
                    board.last_error = str(exc)[:500]
                    if str(exc) == NOT_A_BOARD:
                        board.enabled = False
                    else:
                        board.fail_streak += 1
                        board.next_scan_at = self._now() + min(BACKOFF_BASE * 2 ** (board.fail_streak - 1), BACKOFF_MAX)
                    log.warning("Greenhouse board %s failed: %s", board.token, exc)
                else:
                    board.fail_streak, board.last_error = 0, ""
                    board.last_scan_at, board.next_scan_at = self._now(), self._now() + BOARD_INTERVAL
                session.commit()
            live = {b.id for b in boards if b.enabled}
        if attempted and failures == attempted and not any(self._postings.get(i) for i in live):
            raise PortalError("All Greenhouse boards failed")
        found: dict[str, JobPosting] = {}
        for board_id in live:
            for p in self._postings.get(board_id, ()):
                found.setdefault(p.portal_job_id, p)
        return list(found.values())

    async def fetch_details(self, posting: JobPosting) -> JobDetail:
        return JobDetail(description=posting.description, external_url=posting.external_url)

    async def sweep_closed(self, session, now: datetime) -> int:
        """Close Review jobs that a board fetched in this scan (at or after `now`, the scan's start) no longer
        lists. Jobs stored after the fetch are left alone. Free: no requests."""
        from sqlalchemy import or_

        from jobapp.models import Application, Job
        from jobapp.portals.closed import CLOSABLE_STATUSES, close_application

        fresh, self._fresh = self._fresh, {}
        if not fresh:
            return 0
        apps = session.scalars(select(Application).join(Job, Application.job_id == Job.id).where(
            Application.status.in_(CLOSABLE_STATUSES),
            or_(Job.portal == "greenhouse", Job.external_kind == "greenhouse"))).all()
        closed = 0
        def utc(t: datetime) -> datetime:
            return t if t.tzinfo else t.replace(tzinfo=timezone.utc)

        for app in apps:
            gh = parse_job_url(app.job.url) or parse_job_url(app.job.external_url)
            entry = fresh.get(gh.token.lower()) if gh else None
            if entry is None or utc(entry[0]) < utc(now) or utc(app.job.first_seen_at) > utc(entry[0]):
                continue
            if gh.job_id not in entry[1]:
                close_application(session, app, now, "greenhouse")
                closed += 1
        session.commit()
        return closed

    # ---- apply -----------------------------------------------------------------------------------

    async def _browser_page(self) -> Page:
        from jobapp.browser import open_page

        return await open_page(await self._browser.context("greenhouse"))

    async def _gmail_code(self, company: tuple[str, ...], since: datetime, timeout_s: float) -> str | None:
        async with httpx.AsyncClient(timeout=30) as http:
            client = gmail.build_gmail_client(self._settings or get_settings(), http)
            return await gmail.find_greenhouse_code(client, company, since, timeout_s=timeout_s)

    def _resume(self, job: Job, settings: Settings) -> Path | None:
        if not settings.resume_path:
            return None
        if self._session_factory is None:
            return Path(settings.resume_path)
        with self._session_factory() as session:
            return resume_for(session, getattr(job, "id", None), settings)

    async def _questions(self, gh: GreenhouseJob) -> dict | ApplyResult:
        try:
            r = await self._client().get(f"{api_base(gh.token, gh.api_host)}/jobs/{gh.job_id}",
                                         params={"questions": "true"})
        except httpx.HTTPError as exc:
            return ApplyResult("failed", reason=f"Couldn't read the job's questions ({type(exc).__name__})")
        if r.status_code == 404:
            return ApplyResult("failed", reason=JOB_CLOSED, closed=True)
        if r.status_code != 200:
            return ApplyResult("failed", reason=f"Couldn't read the job's questions (HTTP {r.status_code})")
        try:
            body = r.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            return ApplyResult("failed", reason="Couldn't read the job's questions")
        return body

    async def _education(self, gh: GreenhouseJob, school: str) -> EducationLists | None:
        """Greenhouse's own lists for the Education block (public, like the questions)."""
        async def names(kind: str, **params) -> tuple[str, ...]:
            r = await self._client().get(f"{api_base(gh.token, gh.api_host)}/education/{kind}", params=params)
            r.raise_for_status()
            return tuple(str(i["text"]).strip() for i in r.json()["items"])

        try:
            return EducationLists(await names("schools", term=school) if school else (),
                                  await names("degrees"), await names("disciplines"))
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            log.warning("Greenhouse education lists for %s failed: %s", gh.token, type(exc).__name__)
            return None

    async def apply(self, job: Job, bank: AnswerBank, *, takeover: TakeoverSession | None = None) -> ApplyResult:
        """Plan every answer from the job's public question list, then fill Greenhouse's own form and
        submit. Unknown required questions come back as needs_answer before any page opens. A
        challenge stops the robot (Take over hands the page to the owner when one is running)."""
        settings = self._settings or get_settings()
        gh = parse_job_url(job.url if job.portal == "greenhouse" else job.external_url)
        if gh is None:
            return ApplyResult("failed", reason="Not a Greenhouse job link")
        resume = self._resume(job, settings)
        if resume is None or not resume.is_file() or not os.access(resume, os.R_OK):
            return ApplyResult("failed", reason=f"Resume file not found: {settings.resume_path}")
        questions = await self._questions(gh)
        if isinstance(questions, ApplyResult):
            return questions
        education = None
        if questions.get("education") == "education_required":
            education = await self._education(gh, saved_school(bank))
            if education is None:
                return ApplyResult("failed", reason="Couldn't read Greenhouse's school and degree lists")
        plan = plan_answers(questions, bank, resume, settings.owner_email, education)
        used = list(plan.used_entry_ids)
        if plan.blocker:
            return ApplyResult("failed", reason=plan.blocker, used_entry_ids=used)
        if plan.unknown:
            return ApplyResult("needs_answer", questions=list(plan.unknown), used_entry_ids=used)
        names = tuple(dict.fromkeys(n for n in (job.company, questions.get("company_name"), gh.token) if n))
        run = _Run(job=job, gh=gh, fills=plan.fills, used=used, names=names)
        try:
            async with asyncio.timeout(APPLY_DEADLINE_SECONDS) as deadline:
                if takeover is not None:
                    takeover.watch(deadline)  # the owner's time on the page does not count
                run.page = await self._open_apply_page()
                result = await self._run(run, takeover)
        except TimeoutError:
            result = ApplyResult("failed", reason=SUBMITTED_UNCONFIRMED if run.submitted
                                 else f"Apply took longer than {APPLY_DEADLINE_SECONDS} s")
        except Exception as exc:
            log.exception("Greenhouse apply for %s crashed", job.company)
            result = ApplyResult("failed", reason=SUBMITTED_UNCONFIRMED if run.submitted
                                 else f"Unexpected error: {type(exc).__name__}")
        page = run.page
        if page is not None:
            if result.outcome == "failed" and result.screenshot is None:
                try:
                    result = replace(result, screenshot=await asyncio.wait_for(page.screenshot(), PAGE_BUDGET_S))
                except Exception:
                    pass
            if result.outcome != "applied":
                try:
                    result = replace(result, page_html=await asyncio.wait_for(page.content(), PAGE_BUDGET_S))
                except Exception:
                    pass
            try:
                await asyncio.wait_for(page.close(), PAGE_BUDGET_S)
            except Exception:
                log.debug("closing the Greenhouse apply page failed")
        log.info("Greenhouse apply for %s: %s %s", job.company, result.outcome, result.reason)
        return result

    async def _run(self, run: _Run, takeover: TakeoverSession | None) -> ApplyResult:
        """Fill and submit; `run.submitted` is set the moment Submit is clicked, so any later failure,
        timeout or crash reports that the application may already have gone out."""
        from jobapp.takeover import drive, submit_guard

        page, job, gh, used = run.page, run.job, run.gh, run.used

        async def handover(result: ApplyResult) -> ApplyResult:
            if takeover is None:
                return result
            return await drive(takeover, page, result, confirmed=lambda: self._confirmed(page), resume=None)

        captcha = ApplyResult("failed", reason=f"CAPTCHA on {job.company} — apply manually", used_entry_ids=used)
        await page.goto(embed_url(gh), wait_until="domcontentloaded")
        if await form.closed(page):
            return ApplyResult("failed", reason=JOB_CLOSED, closed=True)
        if await form.challenge(page):
            return await handover(captcha)
        try:
            await form.fill_form(page, run.fills)
        except form.FillError as exc:
            return await handover(ApplyResult("failed", reason=f"Couldn't fill the form: {exc}", used_entry_ids=used))
        if await form.challenge(page):
            return await handover(captcha)
        clicked = self._now()
        async with submit_guard(takeover):
            run.submitted = True  # from here on, a failure may follow a sent application
            await page.get_by_role("button", name=re.compile(r"submit application", re.I)).first.click()
        state = await form.outcome(page)
        if state == "code":
            code = await self._security_code(run.names, clicked, CODE_WAIT_SECONDS)
            if not code:
                return ApplyResult("failed", reason=f"{SUBMITTED_UNCONFIRMED}: no Greenhouse security code for "
                                   f"{job.company} in Gmail within 3 min", used_entry_ids=used)
            try:
                async with submit_guard(takeover):
                    await form.enter_code(page, code)
            except form.FillError as exc:
                return ApplyResult("failed", reason=f"{SUBMITTED_UNCONFIRMED}: {exc}", used_entry_ids=used)
            state = await form.outcome(page)
        if state == "applied":
            return ApplyResult("applied", used_entry_ids=used)
        if state == "challenge":
            return await handover(captcha)
        if state == "errors":
            errors = "; ".join(await form.field_errors(page)) or "the form shows errors"
            return await handover(ApplyResult("failed", reason=f"Greenhouse refused the form: {errors}",
                                              used_entry_ids=used))
        return ApplyResult("failed", reason=SUBMITTED_UNCONFIRMED, used_entry_ids=used)

    @staticmethod
    async def _confirmed(page: Page) -> bool:
        return await form.outcome(page, wait_s=0) == "applied"

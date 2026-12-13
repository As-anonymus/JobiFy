"""Greenhouse: jobs from the public Job Board API (no browser, no login) and the apply robot."""
from __future__ import annotations

import asyncio
import html
import logging
import random
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Awaitable, Callable

import httpx
from sqlalchemy import select

from jobapp.matching import ProfileSpec
from jobapp.models import GreenhouseCompany
from jobapp.portals.base import JobDetail, JobPosting, PortalError
from jobapp.portals.greenhouse.urls import GreenhouseJob, api_base, job_page_url
from jobapp.portals.text import strip_html
from jobapp.timeutil import now_utc

if TYPE_CHECKING:
    from jobapp.answers import AnswerBank
    from jobapp.models import Job

log = logging.getLogger(__name__)

BOARD_INTERVAL = timedelta(hours=6)
BACKOFF_BASE = timedelta(minutes=30)
BACKOFF_MAX = timedelta(hours=6)
GAP_SECONDS = (2.0, 5.0)
NOT_A_BOARD = "Not a Greenhouse board"
TIMEOUT = 30.0


class BoardFailure(Exception):
    pass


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


class GreenhouseAdapter:
    name = "greenhouse"
    details_inline = True  # the board list carries the description

    def __init__(self, session_factory, *, http: httpx.AsyncClient | None = None, settings=None, browser=None,
                 now: Callable[[], datetime] = now_utc, sleep: Callable[[float], Awaitable] = asyncio.sleep,
                 rng: random.Random | None = None) -> None:
        self._session_factory = session_factory
        self._http = http
        self._settings = settings
        self._browser = browser
        self._now = now
        self._sleep = sleep
        self._rng = rng or random.Random()
        self._postings: dict[int, list[JobPosting]] = {}  # last good list per board, for later profiles

    def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=TIMEOUT)
        return self._http

    async def _load(self, board: GreenhouseCompany) -> list[JobPosting]:
        try:
            r = await self._client().get(f"{api_base(board.token, board.api_host)}/jobs", params={"content": "true"})
        except httpx.HTTPError as exc:
            raise BoardFailure(f"network error ({type(exc).__name__})") from exc
        if r.status_code == 404:
            raise BoardFailure(NOT_A_BOARD)
        if r.status_code != 200:
            raise BoardFailure(f"HTTP {r.status_code}")
        try:
            return to_postings(board, r.json())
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
                except BoardFailure as exc:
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

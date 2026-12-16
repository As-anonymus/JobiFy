"""Inbox sorter: reads recent Gmail (read-only) for emails about your applications and sorts them on this
Mac with the local model: interview, assessment, rejection or offer. It only SUGGESTS: each one shows on
Home with the email's own words, and the tracker changes only when the owner taps. Without the local model
or Gmail it does nothing; email text never leaves the Mac."""
from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from datetime import timedelta
from email.utils import parseaddr

import httpx
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import push
from .gmail import GmailNotConnected
from .ingest import _norm
from .local_llm import chat_json
from .models import AppSettings, Application, Job, MailSignal
from .timeutil import now_utc

log = logging.getLogger(__name__)

INTERVAL = timedelta(minutes=15)
FIRST_RUN = timedelta(minutes=2)
QUERY = "newer_than:3d -category:promotions -category:social -from:me"
MAX_MESSAGES = 100  # 72 in 3 days seen 2026-12-16: 40 could miss some on a busy day
WATCHED = ("applied", "interview")  # an interview can still turn into an offer or a rejection
SIGNAL_KINDS = ("interview", "shortlisted", "assessment", "rejection", "offer")
# A first word too common to name one company on its own ("Global", "Data"...): only the full name counts then.
_GENERIC = frozenset("""global group data tech technology technologies solution solutions consulting consultants india
services service systems software digital info infotech labs the first new united national international""".split())

SYSTEM = (
    "You sort emails about the user's job applications. Reply only with JSON: "
    '{"kind": "...", "evidence": "..."}. kind is one of: '
    '"interview" (invites to, or schedules, an interview, call or discussion with the company), '
    '"shortlisted" (says the user is shortlisted or moved to the next stage, with no interview time yet), '
    '"assessment" (a test, assignment or coding challenge to complete), '
    '"rejection" (they will not move forward with the user), '
    '"offer" (a job offer), '
    '"received" (only confirms the application arrived), '
    '"other" (anything else: job alerts, newsletters, marketing, lists of jobs, and a recruiter inviting the '
    'user to apply for a job, which is NOT an interview). '
    "evidence is the one sentence copied exactly from the email that shows the kind."
)


def company_keys(company: str) -> list[str]:
    """How an email may name the company: its full name, and its first word when that is distinctive."""
    full = _norm(company)
    keys = [full] if len(full) >= 3 else []
    first = full.split()[0] if full else ""
    if len(first) >= 4 and first not in _GENERIC and first != full:
        keys.append(first)
    return keys


def match_application(apps: list[Application], sender: str, subject: str, body: str) -> Application | None:
    """The application this email is about: its company named in the sender's name, the subject or the
    start of the body (the longest name wins; the most recent application at that company)."""
    name, _ = parseaddr(sender)
    text = f" {_norm(f'{name} {sender} {subject} {body[:1500]}')} "
    best: tuple[int, Application] | None = None
    for app in apps:
        for key in company_keys(app.job.company):
            if f" {key} " in text and (best is None or len(key) > best[0] or
                                       (len(key) == best[0] and app.updated_at > best[1].updated_at)):
                best = (len(key), app)
    return best[1] if best else None


def _plain(s: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s.lower()).split())


async def classify(sender: str, subject: str, body: str, model: str | None,
                   http: httpx.AsyncClient | None = None) -> tuple[str, str] | None:
    """(kind, evidence); None when the local model isn't available. A kind whose evidence is not the
    email's own words is "other": the model may not invent a reason."""
    reply = await chat_json(SYSTEM, f"From: {sender}\nSubject: {subject}\n\n{body[:3000]}", model, http)
    if reply is None:
        return None
    kind, evidence = str(reply.get("kind", "other")).lower(), " ".join(str(reply.get("evidence", "")).split())
    if kind not in SIGNAL_KINDS:
        return "other", ""
    said = _plain(evidence)
    if len(said.split()) < 2 or said not in _plain(f"{subject} {body}"):
        return "other", ""
    if kind == "interview" and re.search(r"\bapply now\b|\bjob invite\b", said):  # an invite to apply (live 2026-12-16)
        return "other", ""
    if not CUES[kind].search(said):  # the small model drifts ("you would be a great fit!" as an interview)
        return "other", ""
    return kind, evidence[:300]


# Each verdict needs its own kind of words in the quoted sentence: the model finds, the words confirm.
CUES = {
    "interview": re.compile(r"\binterview|\bcall\b|\bdiscussion\b|\bschedul|\bslot\b|\bround\b|\bzoom\b|\bteams\b|\bmeet"),
    "assessment": re.compile(r"\btest\b|assessment|assignment|challenge|hackerrank|codility|hackerearth|exercise|\bquiz"),
    "rejection": re.compile(r"\bnot\b|unfortunately|other candidates|\bregret|unsuccessful|disappoint|decided|"
                            r"move forward|moving forward|no longer|another role|another position"),
    "offer": re.compile(r"\boffer\b|\boffered\b"),
    "shortlisted": re.compile(r"shortlist|short listed|next (round|stage|step)|moved forward to|selected for"),
}


LABELS = {"interview": "looks like an interview invite", "shortlisted": "says you're shortlisted", "assessment": "looks like a test or assignment",
          "rejection": "looks like a rejection", "offer": "looks like an offer"}


class InboxSorter:
    def __init__(self, session_factory: Callable[[], Session], gmail_factory: Callable[[], object], *,
                 http: httpx.AsyncClient | None = None) -> None:
        self._session_factory = session_factory
        self._gmail_factory = gmail_factory
        self._http = http
        self._scheduler = AsyncIOScheduler(job_defaults={"misfire_grace_time": None, "coalesce": True})
        self._lock = asyncio.Lock()

    def start(self) -> None:
        self._scheduler.add_job(self._safe_run, "interval", seconds=INTERVAL.total_seconds(), id="inbox",
                                next_run_time=now_utc() + FIRST_RUN)
        self._scheduler.start()

    async def stop(self) -> None:
        if self._scheduler.running:
            self._scheduler.shutdown(wait=False)

    async def _safe_run(self) -> None:
        try:
            await self.run_once()
        except Exception:
            log.exception("inbox pass failed")

    async def run_once(self) -> dict:
        stats = {"read": 0, "signals": 0}
        if self._lock.locked():
            return stats
        async with self._lock:
            with self._session_factory() as session:
                apps = list(session.scalars(select(Application).join(Job).where(Application.status.in_(WATCHED))))
                if not apps:
                    return stats
                settings = session.get(AppSettings, 1)
                model = settings.ai_local_model if settings else None
                try:
                    client = self._gmail_factory()
                    ids = await client.search(QUERY, max_results=MAX_MESSAGES)
                except GmailNotConnected:
                    return stats
                seen = set(session.scalars(select(MailSignal.gmail_id).where(MailSignal.gmail_id.in_(ids))))
                for mid in [i for i in ids if i not in seen]:
                    sender, subject, body = await client.get_text(mid)
                    app = match_application(apps, sender, subject, body)
                    kind, evidence = "other", ""
                    if app is not None:
                        got = await classify(sender, subject, body, model, self._http)
                        if got is None:  # the local model isn't running: leave it for a later pass
                            break
                        kind, evidence = got
                    signal = MailSignal(gmail_id=mid, application_id=app.id if app and kind in SIGNAL_KINDS else None,
                                        kind=kind, state="new" if app and kind in SIGNAL_KINDS else "ignored",
                                        sender=sender[:200], subject=subject[:300], evidence=evidence,
                                        received_at=await client.internal_date(mid))
                    session.add(signal)
                    session.commit()
                    stats["read"] += 1
                    if signal.state == "new":
                        stats["signals"] += 1
                        push.notify("mail_signal", f"{app.job.company}: email {LABELS[kind]}", evidence[:120], "/")
        return stats

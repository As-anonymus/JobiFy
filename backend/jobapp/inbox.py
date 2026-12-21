"""Inbox sorter: reads recent Gmail (read-only) for emails about your applications and sorts them on this
Mac with the local model: interview, assessment, rejection or offer. It only SUGGESTS: each one shows on
Home with the email's own words, and the tracker changes only when the owner taps. Without the local model
or Gmail it does nothing; email text never leaves the Mac."""
from __future__ import annotations

import asyncio
import base64
import logging
import re
from collections.abc import Callable
from datetime import timedelta
from email.utils import parseaddr

import httpx
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from . import naukri_mail, push
from .gmail import GmailNotConnected
from .ingest import _norm
from .local_llm import chat_json
from .models import AppSettings, Application, Job, MailSignal, PortalMessage
from .portals.text import html_text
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
    found: list[tuple[int, Application]] = []
    for app in apps:
        keys = [len(k) for k in company_keys(app.job.company) if f" {k} " in text]
        if keys:
            found.append((max(keys), app))
    if not found:
        return None
    longest = max(n for n, _ in found)
    candidates = [app for n, app in found if n == longest]
    # Two roles at one company: the role the email names (the longest title found), else the most recent.
    named = [app for app in candidates if (t := _norm(app.job.title)) and f" {t} " in text]
    return max(named or candidates, key=lambda a: (len(_norm(a.job.title)) if named else 0, a.updated_at))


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
        if kind == "interview" and CUES["assessment"].search(said):  # a screening questionnaire (Thales, 2026-12-21)
            return "assessment", evidence[:300]
        return "other", ""
    return kind, evidence[:300]


# Each verdict needs its own kind of words in the quoted sentence: the model finds, the words confirm.
CUES = {
    "interview": re.compile(r"\binterview|\bcall\b|\bdiscussion\b|\bschedul|\bslot\b|\bround\b|\bzoom\b|\bteams\b|\bmeet"),
    "assessment": re.compile(r"\btest\b|assessment|assignment|questionnaire|screening questions|screening process|few questions|challenge|hackerrank|codility|hackerearth|exercise|\bquiz"),
    "rejection": re.compile(r"\bnot\b|unfortunately|other candidates|\bregret|unsuccessful|disappoint|decided|"
                            r"move forward|moving forward|no longer|another role|another position"),
    "offer": re.compile(r"\boffer\b|\boffered\b"),
    "shortlisted": re.compile(r"shortlist|short listed|next (round|stage|step)|moved forward to|selected for"),
}


# --- Recruiter outreach (v1.7.0): a person at a company offering the user a role, with no application yet ---

OUTREACH_SYSTEM = (
    "You read one email. Decide if it is a recruiter or hiring manager personally reaching out to the user about "
    "a specific job opening at a named company. Job alerts, newsletters, lists of many jobs, course or event "
    "promotions, and replies about an application the user already sent are NOT outreach. Reply only with JSON: "
    '{"outreach": true or false, "company": "...", "role": "...", "evidence": "..."}. company is the hiring '
    "company (not a job site), role the job title, both as written in the email. evidence is one sentence copied "
    "exactly from the email that offers the role."
)
# Mail from job sites, alerts and no-reply senders is never a person reaching out.
_NOT_A_PERSON = re.compile(
    r"(no-?reply|do-?not-?reply|notification|newsletter|alert|digest|updates?|info|marketing|mailer|news)@|"
    r"@([\w-]+\.)*(naukri|linkedin|instahyre|indeed|glassdoor|foundit|monster|iimjobs|hirist|cutshort|wellfound|"
    r"unstop|internshala|apna|shine|timesjobs|google|github|medium|substack)\.", re.I)
_ROLE_WORDS = re.compile(r"opportunit|opening|\bposition|\brole\b|\bhiring\b|vacanc|\bjob\b|requirement|\bjd\b")
_OFFER_CUES = re.compile(r"opportunit|opening|position|\brole\b|hiring|interested|profile|candidature|fit|"
                         r"looking for|connect|vacanc|requirement|\bjd\b|job")


_JOB_SITE = re.compile(r"\b(naukri|nvite|instahyre|linkedin|indeed|glassdoor|foundit|monster|iimjobs|hirist|cutshort|"
                       r"wellfound|apna|shine|timesjobs)\b", re.I)
_NAUKRI_RELAY = re.compile(r"^[a-z][\w.-]*?([A-Za-z0-9+/]{8,}={0,2})@naukri\.com$")


def _job_site_relay(addr: str) -> bool:
    """A recruiter's own message passed on by a job site: Instahyre's messages@, or Naukri's
    name+base64(recruiter's domain)@naukri.com (live 2026-12-18), never the site's own alerts."""
    if addr.lower() == "messages@instahyre.com":
        return True
    m = _NAUKRI_RELAY.match(addr)
    if not m:
        return False
    tail = m.group(1)
    for start in range(len(tail) - 7):  # the name and the base64 run together: find where the domain starts
        chunk = tail[start:]
        try:
            domain = base64.b64decode(chunk + "=" * (-len(chunk) % 4), validate=True).decode("ascii")
        except (ValueError, UnicodeDecodeError):
            continue
        if re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", domain, re.I):
            return True
    return False


def maybe_outreach(sender: str, subject: str, body: str) -> bool:
    """Cheap filter before the local model: a person's address (or a recruiter's message relayed by a job
    site), and job words in the subject or opening."""
    _, addr = parseaddr(sender)
    if not addr or (_NOT_A_PERSON.search(addr) and not _job_site_relay(addr)):
        return False
    return bool(_ROLE_WORDS.search(_plain(f"{subject} {body[:1500]}")))


async def classify_outreach(sender: str, subject: str, body: str, model: str | None,
                            http: httpx.AsyncClient | None = None) -> tuple[str, str, str] | None | bool:
    """(company, role, evidence) for a recruiter's outreach; False when it is not one; None when the local
    model isn't available. The company must be named in the email and the evidence be its own words."""
    reply = await chat_json(OUTREACH_SYSTEM, f"From: {sender}\nSubject: {subject}\n\n{body[:3000]}", model, http)
    if reply is None:
        return None
    if reply.get("outreach") is not True:
        return False
    company = " ".join(str(reply.get("company", "")).split())[:120]
    role = " ".join(str(reply.get("role", "")).split())[:160]
    evidence = " ".join(str(reply.get("evidence", "")).split())
    text = _plain(f"{sender} {subject} {body}")
    said = _plain(evidence)
    if not company or _plain(company) not in text:
        return False
    if _JOB_SITE.search(company):  # the site, not the employer: Naukri's relay names the company as the sender
        name = parseaddr(sender)[0].strip()
        if not (_NAUKRI_RELAY.match(parseaddr(sender)[1]) and name and not _JOB_SITE.search(name)
                and _plain(name) in _plain(f"{subject} {body}")):
            return False
        company = name[:120]
    if role and _plain(role) not in text:
        role = ""
    if len(said.split()) >= 3 and said in text and _OFFER_CUES.search(said):
        return company, role, evidence[:300]
    # The model saw it but quoted a greeting ("Dear Candidate", live Medlify 2026-12-18): the subject is the
    # evidence when it names the role and is about a job ("Job Opportunity_Senior ML Engineer_ Medlify").
    subj = _plain(subject)
    if role and _plain(role) in subj and _ROLE_WORDS.search(subj):
        return company, role, " ".join(subject.split())[:300]
    return False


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
                    body = html_text(body)  # the model and the matching read words, not HTML
                    if await self._recruiter_message(session, client, mid, sender, subject, body):
                        session.add(MailSignal(gmail_id=mid, kind="message", state="ignored", sender=sender[:200],
                                               subject=subject[:300], evidence="", outreach_checked=True,
                                               received_at=await client.internal_date(mid)))
                        session.commit()
                        stats["read"] += 1
                        stats["messages"] = stats.get("messages", 0) + 1
                        continue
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
                                        received_at=await client.internal_date(mid), outreach_checked=True)
                    if app is None:
                        found = await self._outreach(sender, subject, body, model)
                        if found is None:
                            break
                        if found:
                            signal.kind, signal.state = "outreach", "new"
                            signal.company, signal.role, signal.evidence = found
                    session.add(signal)
                    session.commit()
                    stats["read"] += 1
                    if signal.state == "new":
                        stats["signals"] += 1
                        if signal.kind == "outreach":
                            push.notify("mail_signal", f"{signal.company}: a recruiter reached out",
                                        signal.role or signal.subject[:120], "/")
                        else:
                            push.notify("mail_signal", f"{app.job.company}: email {LABELS[kind]}", evidence[:120], "/")
                await self._recheck(session, client, ids, model)
                await self._earlier_messages(session, client, ids)
        return stats

    async def _recruiter_message(self, session: Session, client, mid: str, sender: str, subject: str,
                                 body: str) -> bool:
        """A recruiter's message passed on by Naukri: kept as a message (Home and the job's page)."""
        mail = naukri_mail.read(sender, subject, body)
        if mail is None:
            return False
        naukri_mail.store(session, mid, mail, await client.internal_date(mid), now_utc())
        return True

    async def _earlier_messages(self, session: Session, client, ids: list[str]) -> None:
        """Naukri recruiter mail read before v1.16.0 and set aside as "other" (still in the last 3 days)."""
        stored = select(PortalMessage.message_id).where(PortalMessage.portal == naukri_mail.PORTAL)
        rows = session.scalars(select(MailSignal).where(
            MailSignal.gmail_id.in_(ids), MailSignal.kind == "other", MailSignal.sender.like("%@messages.naukri.com%"),
            MailSignal.gmail_id.not_in(stored))).all()
        for signal in rows:
            sender, subject, body = await client.get_text(signal.gmail_id)
            if await self._recruiter_message(session, client, signal.gmail_id, sender, subject, html_text(body)):
                signal.kind = "message"
            session.commit()

    async def _outreach(self, sender: str, subject: str, body: str, model: str | None):
        """(company, role, evidence), False, or None when the local model isn't running."""
        if not maybe_outreach(sender, subject, body):
            return False
        return await classify_outreach(sender, subject, body, model, self._http)

    async def _recheck(self, session: Session, client, ids: list[str], model: str | None) -> None:
        """Mail read before v1.7.0 and set aside (still in the last 3 days): looked at once for outreach."""
        rows = session.scalars(select(MailSignal).where(
            MailSignal.gmail_id.in_(ids), MailSignal.state == "ignored", MailSignal.application_id.is_(None),
            or_(MailSignal.outreach_checked.is_(None), MailSignal.outreach_checked.is_(False)))).all()
        for signal in rows:
            sender, subject, body = await client.get_text(signal.gmail_id)
            found = await self._outreach(sender, subject, html_text(body), model)
            if found is None:
                return
            signal.outreach_checked = True
            if found:
                signal.kind, signal.state = "outreach", "new"
                signal.company, signal.role, signal.evidence = found
            session.commit()

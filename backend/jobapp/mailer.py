"""Recruiter email: queue a mail when an application is applied (or handed off), send it from the owner's
Gmail inside the sending window, send one follow-up in the same thread when nobody replied, and track
replies. A mail is the profile template, or one the owner composed (an AI draft the owner read, edited and
sent: never one the app writes and sends by itself). Never logs a mail body, address or attachment."""
from __future__ import annotations

import asyncio
import logging
import mimetypes
import random
from collections.abc import Callable
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr, getaddresses, make_msgid
from pathlib import Path

import httpx
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import push
from .answers import get_owner_name
from .config import Settings
from .gmail import GmailClient, GmailNotConnected, GmailSendForbidden
from .models import AppSettings, Application, ApplicationEvent, Job, Mail
from .resume_versions import resume_for
from .timeutil import local_day_bounds, local_tz, now_utc

log = logging.getLogger(__name__)

DEFAULT_FOLLOWUP = (
    "Hi,\n\n"
    "I wanted to follow up on my application for the {role} role at {company}. "
    "I remain very interested and would be glad to share anything else you need.\n\n"
    "Thanks,\n{name}"
)
SUBJECT = "Application: {role} — {name}"
DEDUPE_DAYS = 30
REPLY_WINDOW = timedelta(days=30)
WINDOW_START_HOUR, WINDOW_END_HOUR = 9, 19  # weekdays only
PASS_SLEEP_SECONDS = (300, 600)
SEND_GAP_SECONDS = (20, 60)
CLOSED_STATUSES = ("interview", "rejected", "offer")
STOP_TIMEOUT_SECONDS = 15
BOUNCED = "Bounced \u2014 address not reachable"
MAYBE_SENT = "May have been sent \u2014 check Gmail"


class _RateLimited(Exception):
    """Gmail answered 429: stop this pass and try again at the next one."""
SNIPPET_MAX = 200


def render(template: str, job: Job, app: Application, name: str) -> str:
    """Fill {role}, {company} and {name}; any other {placeholder} is left as written."""
    values = {"role": job.title, "company": job.company, "name": name,
              "matched_skills": ", ".join(str(k) for k in (app.matched_keywords or []))}
    out = template
    for key, value in values.items():
        out = out.replace("{" + key + "}", value or "")
    return out


def compose(*, to_addr: str, from_addr: str, name: str, subject: str, body: str,
            attachment: Path | None = None, message_id: str | None = None,
            in_reply_to: str | None = None) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((name, from_addr))
    msg["To"] = to_addr
    msg["Subject"] = subject
    msg["Message-ID"] = message_id or make_msgid(domain=(from_addr.rsplit("@", 1)[-1] or "localhost"))
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = in_reply_to
    msg.set_content(body)
    if attachment is not None:
        ctype = "application/pdf" if attachment.suffix.lower() in ("", ".pdf") else (
            mimetypes.guess_type(attachment.name)[0] or "application/octet-stream")
        maintype, subtype = ctype.split("/", 1)
        msg.add_attachment(attachment.read_bytes(), maintype=maintype, subtype=subtype, filename=attachment.name)
    return msg


def _norm(text: str) -> str:
    return " ".join((text or "").lower().split())


def queue_mail(session: Session, app: Application, source: str) -> Mail | None:
    """Queue the recruiter mail for `app` (flushed, not committed). None when there is nothing to send:
    mail already queued, no address in the posting, no template on the profile, or (auto only) the master
    switch is off or the address / company+role was mailed before."""
    job, profile = app.job, app.profile
    emails = [e.strip() for e in (job.emails or []) if (e or "").strip()]
    template = (profile.email_template or "").strip() if profile is not None else ""
    if not emails or not template:
        return None
    if session.scalar(select(Mail.id).where(Mail.application_id == app.id)) is not None:
        return None
    to_addr = emails[0]
    if source == "auto":
        settings = session.get(AppSettings, 1)
        if settings is None or not settings.mail_enabled:
            return None
        since = now_utc() - timedelta(days=DEDUPE_DAYS)
        if session.scalar(select(Mail.id).where(func.lower(Mail.to_addr) == to_addr.lower(),
                                                Mail.queued_at >= since).limit(1)) is not None:
            return None
        for other_company, other_title in session.execute(
                select(Job.company, Job.title).join(Application, Application.job_id == Job.id)
                .join(Mail, Mail.application_id == Application.id)):
            if _norm(other_company) == _norm(job.company) and _norm(other_title) == _norm(job.title):
                return None
    mail = Mail(application_id=app.id, to_addr=to_addr, source=source, state="pending",
                subject=SUBJECT.format(role=job.title, name=get_owner_name(session) or "").strip(),
                queued_at=now_utc())
    try:
        with session.begin_nested():
            session.add(mail)
    except IntegrityError:
        return None
    return mail


def bucket(mail: Mail) -> str:
    """The tracker bucket a mail belongs to."""
    if mail.state == "replied":
        return "replied"
    if mail.state in ("failed", "skipped") or (mail.state in ("pending", "sent") and mail.error):
        return "problem"
    if mail.state == "pending":
        return "queued"
    return "followed_up" if mail.followup_state == "sent" else "waiting"


def in_window(now: datetime) -> bool:
    """Weekdays, 09:00-19:00 local time."""
    local = now.astimezone(local_tz())
    return local.weekday() < 5 and WINDOW_START_HOUR <= local.hour < WINDOW_END_HOUR


def sent_today(session: Session, now: datetime) -> int:
    start, end = local_day_bounds(now)
    first = session.scalar(select(func.count()).select_from(Mail).where(Mail.sent_at >= start, Mail.sent_at < end))
    follow = session.scalar(select(func.count()).select_from(Mail)
                            .where(Mail.followup_sent_at >= start, Mail.followup_sent_at < end))
    return (first or 0) + (follow or 0)


def _event(session: Session, app_id: int, kind: str, detail: str, now: datetime) -> None:
    session.add(ApplicationEvent(application_id=app_id, kind=kind, source="gmail", detail=detail, at=now))


class MailWorker:
    def __init__(self, session_factory: Callable[[], Session], gmail_factory: Callable[[], GmailClient], *,
                 settings: Settings | None = None, clock: Callable[[], datetime] = now_utc,
                 sleep=asyncio.sleep, rng: random.Random | None = None) -> None:
        self._session_factory = session_factory
        self._gmail_factory = gmail_factory
        self._settings = settings
        self._clock = clock
        self._sleep = sleep
        self._rng = rng or random.Random()
        self._task: asyncio.Task | None = None
        self._pass_lock = asyncio.Lock()  # a nudge and the loop never run a pass at once
        self._nudged: asyncio.Task | None = None
        self._event_loop: asyncio.AbstractEventLoop | None = None

    def nudge(self) -> None:
        """Run a pass now (the owner just pressed Send), without waiting for the loop's next one.

        Safe from any thread: the sync Send endpoint runs in FastAPI's thread pool, which has no event loop."""
        loop = self._event_loop
        if loop is None or loop.is_closed():
            return  # not started: the loop's next pass sends it
        loop.call_soon_threadsafe(self._spawn_nudge)

    def _spawn_nudge(self) -> None:
        if self._nudged is None or self._nudged.done():
            self._nudged = asyncio.get_running_loop().create_task(self._nudge_pass())

    async def _nudge_pass(self) -> None:
        try:
            await self.run_once()
        except Exception:
            log.exception("mail pass failed")

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._event_loop = asyncio.get_running_loop()
            self._task = self._event_loop.create_task(self._loop())

    async def stop(self) -> None:
        task = self._task
        if task is not None and not task.done():
            task.cancel()
            await asyncio.wait([task], timeout=STOP_TIMEOUT_SECONDS)

    async def _loop(self) -> None:
        while True:
            try:
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("mail pass failed")
            await self._sleep(self._rng.uniform(*PASS_SLEEP_SECONDS))

    # -- one pass -------------------------------------------------------------------------------------

    def _enabled(self) -> bool:
        """On with the Recruiter emails switch, or while an email the owner wrote is waiting or awaiting a reply:
        the switch governs automatic emails, never one the owner composed and sent."""
        with self._session_factory() as session:
            s = session.get(AppSettings, 1)
            if s and s.mail_enabled:
                return True
            return session.scalar(select(Mail.id).where(Mail.body != "", Mail.state.in_(("pending", "sent")),
                                                        Mail.replied_at.is_(None)).limit(1)) is not None

    async def run_once(self) -> dict:
        async with self._pass_lock:
            return await self._run_once()

    async def _run_once(self) -> dict:
        stats = {"replies": 0, "cancelled": 0, "sent": 0, "followups": 0}
        if not self._enabled():
            return stats
        client: GmailClient | None
        try:
            client = self._gmail_factory()
        except GmailNotConnected:
            client = None
        try:
            if client is not None:
                stats["replies"] = await self._check_replies(client)
        except GmailNotConnected:
            client = None
        stats["cancelled"] = self._cancel_followups()
        self._park_interrupted()
        if client is None:
            return stats
        try:
            stats["sent"] = await self._send_pending(client)
            stats["followups"] = await self._send_followups(client)
        except _RateLimited:
            pass
        except (GmailNotConnected, GmailSendForbidden) as exc:
            if isinstance(exc, GmailSendForbidden):
                with self._session_factory() as session:
                    session.get(AppSettings, 1).gmail_can_send = False
                    session.commit()
        return stats

    async def _check_replies(self, client: GmailClient) -> int:
        now = self._clock()
        with self._session_factory() as session:
            rows = session.execute(select(Mail.id, Mail.thread_id).where(
                Mail.state == "sent", Mail.thread_id.is_not(None), Mail.sent_at >= now - REPLY_WINDOW)).all()
        if not rows:
            return 0
        own = (await client.profile_email()).strip().lower()
        if not own:
            return 0  # cannot tell our own messages from replies
        found = 0
        for mail_id, thread_id in rows:
            try:
                messages = await client.thread(thread_id)
            except httpx.HTTPError:
                continue  # this thread is unreadable right now; the next pass tries again
            others = [m for m in sorted(messages, key=lambda m: m["internal_date"]) if not _is_own(m["from"], own)]
            replies = [m for m in others if not _is_bounce(m["from"])]
            if not replies:
                if others:
                    self._mark_bounced(mail_id, now)
                continue
            first = replies[0]
            with self._session_factory() as session:
                mail = session.get(Mail, mail_id)
                if mail is None or mail.state != "sent":
                    continue
                mail.state, mail.replied_at = "replied", first["internal_date"]
                mail.reply_snippet = (first["snippet"] or "")[:SNIPPET_MAX]
                if mail.followup_state == "due":
                    mail.followup_state = "cancelled"
                _event(session, mail.application_id, "replied", mail.reply_snippet, now)
                company, role = mail.application.job.company, mail.application.job.title
                session.commit()
            try:
                push.notify("reply", "Recruiter replied", f"{company} - {role}", "/tracker/mail")
            except Exception:
                log.warning("reply push failed")
            found += 1
        return found

    def _mark_bounced(self, mail_id: int, now: datetime) -> None:
        with self._session_factory() as session:
            mail = session.get(Mail, mail_id)
            if mail is None or mail.state != "sent":
                return
            mail.state, mail.error = "failed", BOUNCED
            if mail.followup_state == "due":
                mail.followup_state = "cancelled"
            _event(session, mail.application_id, "mail_failed", BOUNCED, now)
            session.commit()

    def _park_interrupted(self) -> None:
        """A send that was started but never recorded may have gone out: never re-send it blindly."""
        with self._session_factory() as session:
            for mail in session.scalars(select(Mail).where(Mail.state == "pending",
                                                           Mail.send_started_at.is_not(None))):
                mail.state, mail.error = "failed", MAYBE_SENT
                _event(session, mail.application_id, "mail_failed", MAYBE_SENT, self._clock())
            for mail in session.scalars(select(Mail).where(Mail.state == "sent", Mail.followup_state == "due",
                                                           Mail.followup_started_at.is_not(None))):
                mail.followup_state, mail.error = "cancelled", MAYBE_SENT
            session.commit()

    def _cancel_followups(self) -> int:
        with self._session_factory() as session:
            mails = session.scalars(select(Mail).join(Application, Application.id == Mail.application_id)
                                    .where(Mail.followup_state == "due",
                                           Application.status.in_(CLOSED_STATUSES))).all()
            for mail in mails:
                mail.followup_state = "cancelled"
            session.commit()
            return len(mails)

    def _may_send(self, session: Session, owner: bool = False) -> bool:
        """Automatic emails need the switch, the hours, the cap and no pause. One the owner composed and sent
        needs only Gmail's permission to send: they pressed Send."""
        s = session.get(AppSettings, 1)
        if owner:
            return bool(s and s.gmail_can_send)
        now = self._clock()
        return bool(s and s.mail_enabled and not s.paused and s.gmail_can_send and in_window(now)
                    and sent_today(session, now) < s.daily_mail_cap)

    async def _send_pending(self, client: GmailClient) -> int:
        with self._session_factory() as session:
            # The owner's own emails first, then automatic ones.
            ids = list(session.scalars(select(Mail.id).where(Mail.state == "pending")
                                       .order_by(Mail.body == "", Mail.queued_at, Mail.id)))
        sent = 0
        for mail_id in ids:
            with self._session_factory() as session:
                owner = bool((session.scalar(select(Mail.body).where(Mail.id == mail_id)) or "").strip())
            if sent and not owner:
                await self._sleep(self._rng.uniform(*SEND_GAP_SECONDS))
            with self._session_factory() as session:  # fresh state each time: a pause lands between mails
                if not self._may_send(session, owner=owner):
                    if owner:
                        continue
                    break
                mail = session.get(Mail, mail_id)
                if mail is None or mail.state != "pending":
                    continue
                if await self._send_first(session, client, mail):
                    sent += 1
        return sent

    async def _send_first(self, session: Session, client: GmailClient, mail: Mail) -> bool:
        app, now = mail.application, self._clock()
        job = app.job
        if app.status in CLOSED_STATUSES:
            mail.state, mail.error = "skipped", "The application had already moved on"
            session.commit()
            return False
        name = get_owner_name(session)
        template = (app.profile.email_template or "").strip() if app.profile is not None else ""
        if not name or not (template or mail.body.strip()):
            mail.error = ("Add your first and last name to the answer bank" if not name
                          else "The profile has no email template")
            session.commit()
            return False
        path = resume_for(session, job.id, self._settings)
        if not path.is_file():
            mail.error = "Resume file not found"
            session.commit()
            return False
        from_addr = await client.profile_email()
        own = bool(mail.body.strip())  # the owner's composed mail goes out exactly as they wrote it
        message = compose(to_addr=mail.to_addr, from_addr=from_addr, name=name,
                          subject=mail.subject if own and mail.subject.strip() else SUBJECT.format(role=job.title, name=name),
                          body=mail.body if own else render(template, job, app, name), attachment=path)
        mail.send_started_at = now
        session.commit()  # before Gmail is called: a crash after the send is then detectable
        try:
            gmail_id, thread_id = await client.send(bytes(message), None)
        except httpx.HTTPStatusError as exc:
            mail.send_started_at = None  # Gmail answered with an error: nothing was sent
            code = exc.response.status_code
            if code == 400:
                mail.state, mail.error = "failed", "Gmail rejected the message (400)"
                _event(session, app.id, "mail_failed", mail.error, now)
            else:
                mail.error = "Gmail is busy or unavailable; will retry"
            session.commit()
            if code == 429:
                raise _RateLimited() from None
            return False
        except httpx.TransportError:
            mail.send_started_at, mail.error = None, "Could not reach Gmail; will retry"
            session.commit()
            return False
        except (GmailSendForbidden, GmailNotConnected):
            mail.send_started_at = None
            session.commit()
            raise
        due = now + timedelta(days=(session.get(AppSettings, 1).followup_days or 4))
        mail.state, mail.error, mail.subject = "sent", "", message["Subject"]
        mail.gmail_id, mail.thread_id, mail.message_id = gmail_id, thread_id, message["Message-ID"]
        mail.sent_at, mail.followup_due_at, mail.followup_state = now, due, "due"
        _event(session, app.id, "mail_sent", mail.to_addr, now)
        if own and app.status in ("matched", "needs_answer"):  # a post asking for an email: the mail IS the application
            app.status, app.updated_at = "applied", now
            _event(session, app.id, "applied", "by email", now)
        session.commit()
        return True

    async def _send_followups(self, client: GmailClient) -> int:
        now = self._clock()
        with self._session_factory() as session:
            if not self._may_send(session):
                return 0
            ids = list(session.scalars(select(Mail.id).where(
                Mail.state == "sent", Mail.followup_state == "due", Mail.followup_due_at <= now)
                .order_by(Mail.followup_due_at, Mail.id)))
        sent = 0
        for mail_id in ids:
            if sent:
                await self._sleep(self._rng.uniform(*SEND_GAP_SECONDS))
            with self._session_factory() as session:
                if not self._may_send(session):
                    break
                mail = session.get(Mail, mail_id)
                if mail is None or mail.state != "sent" or mail.followup_state != "due":
                    continue
                if await self._send_followup(session, client, mail):
                    sent += 1
        return sent

    async def _send_followup(self, session: Session, client: GmailClient, mail: Mail) -> bool:
        app, now = mail.application, self._clock()
        if app.status in CLOSED_STATUSES:
            mail.followup_state = "cancelled"
            session.commit()
            return False
        name = get_owner_name(session)
        if not name:
            return False
        s = session.get(AppSettings, 1)
        body = render(s.followup_template or DEFAULT_FOLLOWUP, app.job, app, name)
        message = compose(to_addr=mail.to_addr, from_addr=await client.profile_email(), name=name,
                          subject="Re: " + mail.subject.removeprefix("Re: "), body=body,
                          in_reply_to=mail.message_id)
        mail.followup_started_at = now
        session.commit()  # before Gmail is called, as for the first mail
        try:
            await client.send(bytes(message), mail.thread_id)
        except httpx.HTTPError as exc:
            mail.followup_started_at = None
            session.commit()
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429:
                raise _RateLimited() from None
            return False  # stays due; the next pass tries again
        except (GmailSendForbidden, GmailNotConnected):
            mail.followup_started_at = None
            session.commit()
            raise
        mail.followup_state, mail.followup_sent_at = "sent", now
        _event(session, app.id, "followed_up", mail.to_addr, now)
        session.commit()
        return True


def _is_own(from_header: str, own: str) -> bool:
    addrs = [a.lower() for _, a in getaddresses([from_header]) if a]
    return bool(own) and own in addrs


def _is_bounce(from_header: str) -> bool:
    if "mail delivery subsystem" in from_header.lower():
        return True
    return any(a.lower().split("@")[0] in ("mailer-daemon", "postmaster") for _, a in getaddresses([from_header]) if a)

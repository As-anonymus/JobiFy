"""Recruiter messages from a job site's own inbox (Instahyre's), stored once each and matched to the job's
application: shown on Home while new, and on the job's page. Read only: nothing is ever sent back."""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import push
from .models import Application, Job, PortalMessage

# A message older than this when first read (the first read finds the whole inbox) is kept, but not news.
NEWS_WITHIN = timedelta(days=14)
PUSH_WITHIN = timedelta(days=2)


def known_conv_keys(session: Session, portal: str) -> set[tuple[str, str]]:
    rows = session.execute(select(PortalMessage.conv_id, PortalMessage.conv_key)
                           .where(PortalMessage.portal == portal)).all()
    return {(c, k) for c, k in rows}


def _application(session: Session, portal: str, job_ref: str) -> Application | None:
    if not job_ref:
        return None
    return session.scalar(select(Application).join(Job, Job.id == Application.job_id)
                          .where(Job.portal == portal, Job.portal_job_id == job_ref))


SITE = {"instahyre": "Instahyre", "naukri": "Naukri"}


def store_one(session: Session, portal: str, *, message_id: str, conv_id: str, app: Application | None,
              company: str, job_title: str, sender: str, subject: str, text: str, links: list[dict], url: str,
              sent_at: datetime | None, now: datetime, conv_key: str = "", job_ref: str = "") -> bool:
    """Add one message unless it is stored already; True when it is news (shown on Home, maybe pushed)."""
    if session.scalar(select(PortalMessage.id).where(PortalMessage.portal == portal,
                                                     PortalMessage.message_id == message_id)) is not None:
        return False
    fresh = sent_at is None or now - sent_at <= NEWS_WITHIN
    session.add(PortalMessage(
        portal=portal, message_id=message_id, conv_id=conv_id, conv_key=conv_key,
        application_id=app.id if app else None, job_ref=job_ref,
        company=(app.job.company if app else "") or company, job_title=(app.job.title if app else "") or job_title,
        sender=sender, subject=subject, text=text, links=list(links), url=url,
        state="new" if fresh else "done", sent_at=sent_at, created_at=now))
    if fresh and (sent_at is None or now - sent_at <= PUSH_WITHIN):
        # company and role only: never the message, a name or a link
        push.notify("message", f"New message on {SITE.get(portal, portal)}",
                    " — ".join(x for x in (company, job_title) if x) or "A recruiter wrote", "/")
    return fresh


def store_messages(session: Session, portal: str, messages, now: datetime) -> int:
    """Store the messages not seen before; returns how many are new. Ones already stored take the
    conversation's latest key, so an unchanged conversation is not read again."""
    added = 0
    for m in messages:
        row = session.scalar(select(PortalMessage).where(PortalMessage.portal == portal,
                                                         PortalMessage.message_id == m.message_id))
        if row is not None:
            row.conv_key = m.conv.key
            continue
        added += store_one(session, portal, message_id=m.message_id, conv_id=m.conv.id, conv_key=m.conv.key,
                           app=_application(session, portal, m.conv.job_id), job_ref=m.conv.job_id,
                           company=m.conv.company, job_title=m.conv.job_title, sender=m.sender, subject=m.subject,
                           text=m.text, links=list(m.links), url=m.conv.url, sent_at=m.sent_at, now=now)
    session.commit()
    return added

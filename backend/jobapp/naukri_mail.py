"""A recruiter writing about a job the owner applied to on Naukri: Naukri passes it on by email from
<name>@messages.naukri.com ("Your application for <role> at <company>", often with a form to fill). Stored as
a recruiter message (Home and the job's page), like Instahyre's inbox. Read only: nothing is sent back."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from email.utils import parseaddr
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from .ingest import _norm
from .models import Application, Job
from .portal_inbox import store_one

PORTAL = "naukri"
_SUBJECT = re.compile(r"^\s*your application for\s+(?P<role>.+?)\s+at\s+(?P<company>.+?)\s*$", re.I)
# Where Naukri's own footer starts: everything after it is the site's, not the recruiter's.
_FOOTER = re.compile(r"(?i)applies are a click away|\bunsubscribe\b|you have received this mail|"
                     r"this is a system-generated e-?mail")
_URL = re.compile(r"https?://[^\s<>\"')\]]+")
_FORMS = ("forms.cloud.microsoft", "forms.office.com", "forms.gle", "docs.google.com", "typeform.com",
          "jotform.com", "zfrmz.com", "zohopublic.in")
# Short forms recruiters use in titles: "Sr. ML Engineer" is the "Senior Machine Learning Engineer" applied to.
_ABBR = {"sr": "senior", "jr": "junior", "ml": "machine learning", "ai": "artificial intelligence",
         "ds": "data scientist", "engg": "engineer", "mgr": "manager", "cv": "computer vision"}


@dataclass(frozen=True)
class RecruiterMail:
    sender: str
    company: str
    role: str
    text: str
    links: tuple[dict, ...]


def is_recruiter_mail(sender: str) -> bool:
    return parseaddr(sender)[1].lower().endswith("@messages.naukri.com")


def read(sender: str, subject: str, text: str) -> RecruiterMail | None:
    """The recruiter's words, role, company and links (never Naukri's own); None for other mail."""
    if not is_recruiter_mail(sender):
        return None
    m = _SUBJECT.match(" ".join(subject.split()))
    words = _FOOTER.split(text, maxsplit=1)[0]
    lines = [ln.strip() for ln in words.splitlines() if ln.strip() and ln.strip().lower() != "get app"]
    body = "\n".join(lines)
    links: list[dict] = []
    for url in _URL.findall(body):
        url = url.rstrip(".,;")
        host = (urlsplit(url).hostname or "").lower()
        if not host or host == "naukri.com" or host.endswith(".naukri.com") or any(l["url"] == url for l in links):
            continue
        form = any(host == f or host.endswith(f".{f}") for f in _FORMS)
        links.append({"text": "Open form" if form else "Open link", "url": url})
    return RecruiterMail(sender=parseaddr(sender)[0].strip(), company=m["company"].strip(" .") if m else "",
                         role=m["role"].strip(" .") if m else "", text=body[:4000], links=tuple(links[:3]))


def _title(s: str) -> str:
    return " ".join(_ABBR.get(w, w) for w in _norm(s).split())


def application_for(session: Session, mail: RecruiterMail) -> Application | None:
    """The owner's Naukri application this is about: same company, and the same role once short forms are
    spelt out. None when it can't be told apart (it still shows, just not on a job's page)."""
    if not mail.company:
        return None
    company = _norm(mail.company)
    apps = [a for a in session.scalars(select(Application).join(Job, Job.id == Application.job_id)
                                       .where(Job.portal == PORTAL)).all()
            if company and (_norm(a.job.company) == company or _norm(a.job.company).split()[:1] == company.split()[:1])]
    role = _title(mail.role)
    same = [a for a in apps if role and _title(a.job.title) == role]
    if not same and len(apps) == 1:
        same = apps
    return max(same, key=lambda a: a.updated_at) if same else None


def gmail_link(message_id: str) -> str:
    return f"https://mail.google.com/mail/u/0/#all/{message_id}"


def store(session: Session, message_id: str, mail: RecruiterMail, sent_at: datetime | None, now: datetime) -> bool:
    """Store it once as a recruiter message; True when it is new."""
    app = application_for(session, mail)
    return store_one(session, PORTAL, message_id=message_id, conv_id=message_id, app=app,
                     company=mail.company, job_title=mail.role, sender=mail.sender,
                     subject=f"About your application for {mail.role}" if mail.role else "",
                     text=mail.text, links=list(mail.links), url=gmail_link(message_id), sent_at=sent_at, now=now)

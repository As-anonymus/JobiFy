"""Emails the inbox sorter flagged: shown on Home; the tracker changes only when the owner taps."""
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from email.utils import parseaddr

from jobapp.api.applications import OUTCOME_STATUSES, _change
from jobapp.auth import require_owner
from jobapp.db import get_session
from jobapp.ingest import dedupe_key
from jobapp.models import Application, ApplicationEvent, Job, MailSignal
from jobapp.timeutil import now_utc

router = APIRouter(prefix="/api/inbox", tags=["inbox"], dependencies=[Depends(require_owner)])

STATUS_FOR = {"interview": "interview", "shortlisted": "interview", "assessment": "interview", "rejection": "rejected", "offer": "offer"}


def _signal(session: Session, signal_id: int) -> MailSignal:
    s = session.get(MailSignal, signal_id)
    if s is None or s.state != "new" or s.application_id is None:
        raise HTTPException(status_code=404, detail="Email not found")
    return s


def _same_news(session: Session, s: MailSignal) -> list[MailSignal]:
    """This email and any other new one saying the same about the same job (shown as one card)."""
    return list(session.scalars(select(MailSignal).where(
        MailSignal.state == "new", MailSignal.application_id == s.application_id, MailSignal.kind == s.kind)))


def _outreach(session: Session, signal_id: int) -> MailSignal:
    s = session.get(MailSignal, signal_id)
    if s is None or s.state != "new" or s.kind != "outreach":
        raise HTTPException(status_code=404, detail="Email not found")
    return s


def _outreach_card(s: MailSignal) -> dict:
    name, addr = parseaddr(s.sender)
    return {"id": s.id, "application_id": None, "company": s.company, "title": s.role or s.subject,
            "status": None, "kind": "outreach", "subject": s.subject, "evidence": s.evidence, "mark_as": None,
            "sender": name or addr, "received_at": s.received_at}


@router.get("/signals")
def signals(session: Session = Depends(get_session)) -> list[dict]:
    outreach = session.scalars(select(MailSignal).where(MailSignal.state == "new", MailSignal.kind == "outreach")
                               .order_by(MailSignal.received_at.desc())).all()
    rows = session.scalars(select(MailSignal).where(MailSignal.state == "new", MailSignal.application_id.is_not(None))
                           .order_by(MailSignal.received_at.desc())).all()
    out, shown = [_outreach_card(s) for s in outreach], set()
    for s in rows:
        if (s.application_id, s.kind) in shown:  # several emails saying the same about one job: one card
            continue
        shown.add((s.application_id, s.kind))
        app = s.application
        out.append({"id": s.id, "application_id": s.application_id, "company": app.job.company, "title": app.job.title,
                    "status": app.status, "kind": s.kind, "subject": s.subject, "evidence": s.evidence,
                    "mark_as": STATUS_FOR[s.kind], "received_at": s.received_at})
    return out


@router.post("/signals/{signal_id}/accept")
def accept(signal_id: int, session: Session = Depends(get_session)) -> dict:
    s = _signal(session, signal_id)
    target = STATUS_FOR[s.kind]
    if s.application.status != target:
        _change(session, s.application, ("applied", *OUTCOME_STATUSES), target, "status_set", "owner",
                f"{target} (from an email)")
    for twin in _same_news(session, s):
        twin.state = "accepted"
    session.commit()
    return {"status": target}


@router.post("/signals/{signal_id}/dismiss", status_code=204)
def dismiss(signal_id: int, session: Session = Depends(get_session)) -> Response:
    for twin in _same_news(session, _signal(session, signal_id)):
        twin.state = "dismissed"
    session.commit()
    return Response(status_code=204)


@router.post("/signals/{signal_id}/track")
def track(signal_id: int, session: Session = Depends(get_session)) -> dict:
    """A recruiter's outreach, added to the Tracker as Applied (you're in touch about the role), so later
    emails from that company are matched to it like any application's."""
    s = _outreach(session, signal_id)
    now = now_utc()
    _, addr = parseaddr(s.sender)
    title = s.role or s.subject or "Role from a recruiter email"
    job = Job(portal="careers", portal_job_id=f"mail:{s.gmail_id}", title=title[:300], company=s.company,
              url=f"https://mail.google.com/mail/u/0/#all/{s.gmail_id}", description=s.evidence,
              emails=[addr] if addr else [], found_via="recruiter_email", dedupe_key=dedupe_key(s.company, title))
    session.add(job)
    session.flush()
    app = Application(job_id=job.id, score=0, matched_keywords=[], status="applied", created_at=now, updated_at=now)
    session.add(app)
    session.flush()
    session.add(ApplicationEvent(application_id=app.id, kind="applied", source="owner",
                                 detail="added from a recruiter email", at=now))
    s.application_id, s.state = app.id, "accepted"
    session.commit()
    return {"application_id": app.id}


@router.post("/signals/{signal_id}/ignore", status_code=204)
def ignore(signal_id: int, session: Session = Depends(get_session)) -> Response:
    _outreach(session, signal_id).state = "dismissed"
    session.commit()
    return Response(status_code=204)

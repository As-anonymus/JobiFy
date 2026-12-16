import re
from typing import Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from jobapp.api.schemas import MailOut
from jobapp.ai import AIError, configured_client
from jobapp.answers import Question, get_owner_name, record_answer
from jobapp.mail_draft import BLANK, DraftError, addresses, draft
from jobapp.auth import require_owner
from jobapp.db import get_session
from jobapp.mailer import bucket, queue_mail
from jobapp.models import Application, Mail

router = APIRouter(prefix="/api", tags=["mail"], dependencies=[Depends(require_owner)])

BUCKETS = ("waiting", "followed_up", "replied", "problem", "queued")


def mail_out(mail: Mail) -> MailOut:
    job = mail.application.job
    return MailOut(
        id=mail.id, application_id=mail.application_id, company=job.company, role=job.title,
        to_addr=mail.to_addr, state=mail.state, sent_at=mail.sent_at, followup_due_at=mail.followup_due_at,
        followup_sent_at=mail.followup_sent_at, followup_state=mail.followup_state, replied_at=mail.replied_at,
        reply_snippet=mail.reply_snippet, error=mail.error or "",
        gmail_url=f"https://mail.google.com/mail/u/0/#all/{mail.thread_id}" if mail.thread_id else None)


@router.get("/mail")
def list_mail(state: Literal["waiting", "followed_up", "replied", "problem"] | None = None,
              session: Session = Depends(get_session)) -> dict:
    mails = session.scalars(
        select(Mail).options(selectinload(Mail.application).selectinload(Application.job))
        .order_by(Mail.sent_at.desc().nulls_last(), Mail.id.desc())).all()
    counts = {key: 0 for key in BUCKETS}
    for m in mails:
        counts[bucket(m)] += 1
    items = [mail_out(m) for m in mails if state is None or bucket(m) == state]
    return {"items": items, "counts": counts}


class ComposedIn(BaseModel):
    """The owner's own mail (an AI draft they read and edited). Absent: the profile template is sent."""
    to_addr: str = Field(max_length=254)
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=20, max_length=5000)
    facts: dict[str, str] = Field(default_factory=dict)  # details the owner typed in: saved to the answer bank


def _app(session: Session, app_id: int) -> Application:
    app = session.get(Application, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    return app


@router.post("/applications/{app_id}/mail/draft")
async def draft_mail(app_id: int, request: Request, session: Session = Depends(get_session)) -> dict:
    """An AI draft for the owner to edit (the AI in use: Local or online). Nothing is sent or saved."""
    app = _app(session, app_id)
    if session.scalar(select(Mail.id).where(Mail.application_id == app_id)) is not None:
        raise HTTPException(status_code=409, detail="An email was already queued for this job")
    client = configured_client(session, getattr(request.app.state, "ai_http", None))
    if client is None:
        raise HTTPException(status_code=409, detail="Connect an AI provider in Profile › Email & AI")
    try:
        return await draft(session, app, client)
    except DraftError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    except AIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None


@router.post("/applications/{app_id}/mail", status_code=201, response_model=MailOut)
def send_mail(app_id: int, request: Request, composed: ComposedIn | None = Body(default=None),
              session: Session = Depends(get_session)):
    app = _app(session, app_id)
    if session.scalar(select(Mail.id).where(Mail.application_id == app_id)) is not None:
        raise HTTPException(status_code=409, detail="An email was already queued for this job")
    emails = addresses(app.job) if composed is not None else [e.strip() for e in (app.job.emails or []) if (e or "").strip()]
    if not emails:
        raise HTTPException(status_code=409, detail="This job has no recruiter email address")
    if not get_owner_name(session):
        raise HTTPException(status_code=400, detail="Add your first and last name to the answer bank first")
    if composed is None:
        if app.profile is None or not (app.profile.email_template or "").strip():
            raise HTTPException(status_code=400, detail="Add an email template to this job's profile first")
        mail = queue_mail(session, app, "owner")
    else:
        if composed.to_addr.strip().lower() not in [e.lower() for e in emails]:
            raise HTTPException(status_code=422, detail="Send to one of the post's addresses")
        if BLANK.search(composed.body) or BLANK.search(composed.subject):
            raise HTTPException(status_code=422, detail="Fill in every [[detail]] first")
        for label, value in composed.facts.items():
            if label.strip() and value.strip() and not re.search(r"[\r\n]", label):
                record_answer(session, Question(label.strip()), value.strip())
        mail = Mail(application_id=app.id, to_addr=composed.to_addr.strip(), source="owner", state="pending",
                    subject=" ".join(composed.subject.split()), body=composed.body.strip())
        session.add(mail)
    if mail is None:
        raise HTTPException(status_code=409, detail="An email was already queued for this job")
    session.commit()
    session.refresh(mail)
    worker = getattr(request.app.state, "mail_worker", None)
    if worker is not None and mail.body.strip():
        worker.nudge()  # the owner pressed Send: go now, not at the next pass
    return mail_out(mail)

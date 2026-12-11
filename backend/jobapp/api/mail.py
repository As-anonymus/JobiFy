from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from jobapp.api.schemas import MailOut
from jobapp.answers import get_owner_name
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


@router.post("/applications/{app_id}/mail", status_code=201, response_model=MailOut)
def send_mail(app_id: int, session: Session = Depends(get_session)):
    app = session.get(Application, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    if session.scalar(select(Mail.id).where(Mail.application_id == app_id)) is not None:
        raise HTTPException(status_code=409, detail="An email was already queued for this job")
    if not [e for e in (app.job.emails or []) if (e or "").strip()]:
        raise HTTPException(status_code=409, detail="This job has no recruiter email address")
    if app.profile is None or not (app.profile.email_template or "").strip():
        raise HTTPException(status_code=400, detail="Add an email template to this job's profile first")
    if not get_owner_name(session):
        raise HTTPException(status_code=400, detail="Add your first and last name to the answer bank first")
    mail = queue_mail(session, app, "owner")
    if mail is None:
        raise HTTPException(status_code=409, detail="An email was already queued for this job")
    session.commit()
    session.refresh(mail)
    return mail_out(mail)

"""Emails the inbox sorter flagged: shown on Home; the tracker changes only when the owner taps."""
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from jobapp.api.applications import OUTCOME_STATUSES, _change
from jobapp.auth import require_owner
from jobapp.db import get_session
from jobapp.models import MailSignal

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


@router.get("/signals")
def signals(session: Session = Depends(get_session)) -> list[dict]:
    rows = session.scalars(select(MailSignal).where(MailSignal.state == "new", MailSignal.application_id.is_not(None))
                           .order_by(MailSignal.received_at.desc())).all()
    out, shown = [], set()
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

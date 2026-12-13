from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from jobapp.auth import require_owner
from jobapp.db import get_session
from jobapp.models import Application, ApplicationEvent, ScanLog
from jobapp.portals.base import SOURCE_LABELS, apply_portal

router = APIRouter(prefix="/api", tags=["activity"], dependencies=[Depends(require_owner)])

EVENT_TEXT = {
    "queued": "Queued {job}",
    "applied": "Applied to {job}",
    "failed": "Failed to apply to {job}",
    "needs_answer": "Needs your answer: {job}",
    "mail_sent": "Emailed {job}",
    "followed_up": "Followed up on {job}",
    "mail_failed": "Email failed: {job}",
    "viewed": "Application viewed: {job}",
    "not_shortlisted": "Not shortlisted: {job}",
    "replied": "Reply received: {job}",
    "replied_probable": "Probable reply: {job}",
}


class ActivityItem(BaseModel):
    id: str
    at: datetime
    kind: str
    text: str
    app_id: int | None = None
    portal: str | None = None


def _event_text(event: ApplicationEvent, job) -> str:
    label = f"{job.title} at {job.company}"
    if event.kind == "status_set":
        return f"Moved {label} to {event.detail or 'a new status'}"
    return EVENT_TEXT[event.kind].format(job=label)


def _scan_text(log: ScanLog) -> str:
    name = SOURCE_LABELS.get(log.portal, log.portal.capitalize())
    new = int((log.stats or {}).get("new", 0) or 0)
    return f"{name} scan: {new} new match{'' if new == 1 else 'es'}"


@router.get("/activity", response_model=list[ActivityItem])
def activity(limit: int = Query(30, ge=1, le=100), session: Session = Depends(get_session)):
    kinds = (*EVENT_TEXT, "status_set")
    events = session.scalars(
        select(ApplicationEvent).where(ApplicationEvent.kind.in_(kinds))
        .order_by(ApplicationEvent.at.desc(), ApplicationEvent.id.desc()).limit(limit)
        .options(joinedload(ApplicationEvent.application).joinedload(Application.job))).all()
    logs = session.scalars(select(ScanLog).order_by(ScanLog.at.desc(), ScanLog.id.desc()).limit(limit)).all()
    items = [ActivityItem(id=f"e{e.id}", at=e.at, kind=e.kind, text=_event_text(e, e.application.job),
                          app_id=e.application_id, portal=apply_portal(e.application.job)) for e in events]
    items += [ActivityItem(id=f"s{log.id}", at=log.at, kind="scan", text=_scan_text(log), portal=log.portal)
              for log in logs]
    items.sort(key=lambda i: (i.at, int(i.id[1:])), reverse=True)
    return items[:limit]

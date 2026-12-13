"""Recruiter actions from Naukri's Applies page (observed 2026-12-13): each applied job carries a status
trail; "Application Viewed" and "Not Shortlisted" become Tracker events. Page 1 only: the newest applies."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone, tzinfo
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from jobapp.models import Application, ApplicationEvent, Job

# Only jobs the owner has applied to get recruiter actions (not Review or Skipped cards).
APPLIED_STATUSES = ("applied", "interview", "rejected", "offer")
# Naukri's dates carry no zone; they are India time whatever the Mac's zone is.
NAUKRI_TZ = ZoneInfo("Asia/Kolkata")
# statusValue text (case ignored) -> event kind
_KINDS = {"application viewed": "viewed", "not shortlisted": "not_shortlisted"}


@dataclass(frozen=True)
class RecruiterAction:
    job_id: str
    kind: str  # "viewed" | "not_shortlisted"
    at: datetime | None  # UTC; None when Naukri's date is unreadable


def _when(text, tz: tzinfo) -> datetime | None:
    try:
        return datetime.strptime(str(text).strip(), "%Y-%m-%d %H:%M:%S").replace(tzinfo=tz).astimezone(timezone.utc)
    except ValueError:
        return None


def parse_applies(body: dict, tz: tzinfo) -> list[RecruiterAction]:
    out = []
    for item in (body or {}).get("applyDetails") or []:
        if not isinstance(item, dict) or not str(item.get("jobId") or "").strip():
            continue
        for s in item.get("status") or []:
            kind = _KINDS.get(str((s or {}).get("statusValue") or "").strip().lower()) if isinstance(s, dict) else None
            if kind:
                out.append(RecruiterAction(str(item["jobId"]).strip(), kind, _when(s.get("dateTime"), tz)))
    return out


def note_recruiter_actions(session: Session, actions: list[RecruiterAction], now: datetime) -> int:
    """Add each action once, as an event on the stored Naukri job's application. Statuses are left to the owner."""
    added = 0
    for act in actions:
        app = session.scalar(select(Application).join(Job, Application.job_id == Job.id)
                             .where(Job.portal == "naukri", Job.portal_job_id == act.job_id))
        if app is None or app.status not in APPLIED_STATUSES:
            continue
        if session.scalar(select(ApplicationEvent.id).where(ApplicationEvent.application_id == app.id,
                                                            ApplicationEvent.kind == act.kind).limit(1)):
            continue
        session.add(ApplicationEvent(application_id=app.id, kind=act.kind, source="naukri", at=min(act.at or now, now)))
        added += 1
    session.commit()
    return added

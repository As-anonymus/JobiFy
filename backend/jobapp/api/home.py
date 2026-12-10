from datetime import timedelta

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from jobapp.api.applications import REPLY_KINDS, card, with_relations
from jobapp.api.schemas import HomeOut
from jobapp.apply_queue import ApplyQueue, applied_today
from jobapp.auth import require_owner
from jobapp.db import get_session
from jobapp.models import PORTALS, SOURCE_PORTALS, AppSettings, Application, ApplicationEvent, PortalSettings, PortalState
from jobapp.timeutil import local_day_bounds, now_utc

PIPELINE_STATUSES = ("applied", "interview", "offer", "rejected")

router = APIRouter(prefix="/api", tags=["home"], dependencies=[Depends(require_owner)])


@router.get("/home", response_model=HomeOut)
def home(request: Request, session: Session = Depends(get_session)):
    now = now_utc()
    start, end = local_day_bounds(now)

    def today_count(kind: str) -> int:
        return session.scalar(select(func.count()).select_from(ApplicationEvent).where(
            ApplicationEvent.kind == kind, ApplicationEvent.at >= start, ApplicationEvent.at < end))

    needs_review = session.scalar(
        select(func.count()).select_from(Application)
        .where(Application.status.in_(("matched", "needs_answer"))))

    new_matches = session.scalar(
        select(func.count()).select_from(Application)
        .where(Application.created_at >= start, Application.created_at < end))
    counts = dict(session.execute(
        select(Application.status, func.count()).where(Application.status.in_(PIPELINE_STATUSES))
        .group_by(Application.status)).all())
    replies_7d = session.scalar(select(func.count()).select_from(ApplicationEvent).where(
        ApplicationEvent.kind.in_(REPLY_KINDS), ApplicationEvent.at >= now - timedelta(days=7)))

    registered = set(request.app.state.portals)
    scheduler, queue = request.app.state.scheduler, request.app.state.apply_queue
    portals = []
    for name in (p for p in dict.fromkeys((*PORTALS, *SOURCE_PORTALS)) if p in registered):
        state = session.get(PortalState, name)
        cfg = session.get(PortalSettings, name)
        queued = ApplyQueue.queued_count(session, name)
        portals.append({
            "portal": name,
            "health": state.health if state else "ok",
            "last_error": state.last_error if state else "",
            "next_scan_at": state.next_scan_at if state else None,
            "last_scan_at": state.last_scan_at if state else None,
            # automated applies only, the same count the daily cap uses
            "applied_today": applied_today(session, name, now),
            "daily_apply_cap": cfg.daily_apply_cap if cfg else 25,
            "scanning": bool(scheduler and scheduler.is_scanning(name)),
            "applying": bool(queue and queue.is_applying(name)),
            "queued": queued,
            "queue_wait": ApplyQueue.wait_reason(session, name) if queued else None,
            "last_new": ((state.last_stats if state else None) or {}).get("new", 0),
        })

    needs_you = session.scalars(
        select(Application).where(Application.status.in_(("needs_answer", "failed")))
        .order_by(Application.updated_at.desc(), Application.id.desc()).limit(10)
        .options(*with_relations())).all()
    settings = session.get(AppSettings, 1)

    return {
        "today": {"applied": today_count("applied"), "mails_sent": today_count("mail_sent"),
                  "needs_review": needs_review, "replies": today_count("replied"), "new_matches": new_matches},
        "worker": {"paused": bool(settings and settings.paused), "portals": portals},
        "needs_you": [card(a) for a in needs_you],
        "pipeline": {s: counts.get(s, 0) for s in PIPELINE_STATUSES},
        "replies_7d": replies_7d,
    }

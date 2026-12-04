from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from jobapp.api.applications import card, with_relations
from jobapp.api.schemas import HomeOut
from jobapp.auth import require_owner
from jobapp.db import get_session
from jobapp.models import (PORTALS, AppSettings, Application, ApplicationEvent, Job, PortalSettings,
                           PortalState)
from jobapp.timeutil import local_day_bounds, now_utc

router = APIRouter(prefix="/api", tags=["home"], dependencies=[Depends(require_owner)])


@router.get("/home", response_model=HomeOut)
def home(request: Request, session: Session = Depends(get_session)):
    start, end = local_day_bounds(now_utc())

    def today_count(kind: str, portal: str | None = None) -> int:
        stmt = select(func.count()).select_from(ApplicationEvent).where(
            ApplicationEvent.kind == kind, ApplicationEvent.at >= start, ApplicationEvent.at < end)
        if portal is not None:
            stmt = stmt.join(Application, Application.id == ApplicationEvent.application_id) \
                       .join(Job, Job.id == Application.job_id).where(Job.portal == portal)
        return session.scalar(stmt)

    needs_review = session.scalar(
        select(func.count()).select_from(Application)
        .where(Application.status.in_(("matched", "needs_answer"))))

    registered = set(request.app.state.portals)
    portals = []
    for name in (p for p in PORTALS if p in registered):
        state = session.get(PortalState, name)
        cfg = session.get(PortalSettings, name)
        portals.append({
            "portal": name,
            "health": state.health if state else "ok",
            "last_error": state.last_error if state else "",
            "next_scan_at": state.next_scan_at if state else None,
            "last_scan_at": state.last_scan_at if state else None,
            "applied_today": today_count("applied", name),
            "daily_apply_cap": cfg.daily_apply_cap if cfg else 25,
        })

    needs_you = session.scalars(
        select(Application).where(Application.status.in_(("needs_answer", "failed")))
        .order_by(Application.updated_at.desc(), Application.id.desc()).limit(10)
        .options(*with_relations())).all()
    settings = session.get(AppSettings, 1)

    return {
        "today": {"applied": today_count("applied"), "mails_sent": today_count("mail_sent"),
                  "needs_review": needs_review, "replies": today_count("replied")},
        "worker": {"paused": bool(settings and settings.paused), "portals": portals},
        "needs_you": [card(a) for a in needs_you],
    }

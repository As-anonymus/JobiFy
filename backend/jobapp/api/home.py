from collections import Counter
from datetime import timedelta

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from jobapp.api.applications import REPLY_KINDS, card, ready_to_queue, with_relations
from jobapp.api.schemas import HomeOut
from jobapp.apply_queue import ApplyQueue, applied_today
from jobapp.auth import require_owner
from jobapp.funnel import funnel, stuck_text
from jobapp.db import get_session
from jobapp.models import (PORTALS, Job, SOURCE_PORTALS, AppSettings, Application, ApplicationEvent, PortalSettings,
                           PortalState, Profile, ScanLog)
from jobapp.portals.base import SUBMIT_UNCONFIRMED, apply_portal
from jobapp.timeutil import local_date, local_day_bounds, local_midnight_utc, now_utc

PIPELINE_STATUSES = ("applied", "interview", "offer", "rejected")

SERIES_DAYS = 14

router = APIRouter(prefix="/api", tags=["home"], dependencies=[Depends(require_owner)])


def _count(session: Session, column, lo, hi, *where) -> int:
    return session.scalar(select(func.count()).select_from(column.class_).where(column >= lo, column < hi, *where))


def _daily(times, first_day) -> list[int]:
    """Counts per local day for SERIES_DAYS days from `first_day`, oldest first."""
    out = [0] * SERIES_DAYS
    for at in times:
        i = (local_date(at) - first_day).days
        if 0 <= i < SERIES_DAYS:
            out[i] += 1
    return out


def _metrics_and_series(session: Session, now) -> tuple[dict, dict]:
    week, prev = now - timedelta(days=7), now - timedelta(days=14)
    E, A = ApplicationEvent, Application
    interview = (E.kind == "status_set", E.detail == "interview")
    metrics = {
        "total_applied": session.scalar(select(func.count(func.distinct(E.application_id))).where(E.kind == "applied")),
        "matches_7d": _count(session, A.created_at, week, now),
        "replies_7d": _count(session, E.at, week, now, E.kind.in_(REPLY_KINDS)),
        "interviews": session.scalar(select(func.count()).select_from(A).where(A.status == "interview")),
        "applied_7d": _count(session, E.at, week, now, E.kind == "applied"),
        "interviews_7d": _count(session, E.at, week, now, *interview),
        "prev": {
            "matches_7d": _count(session, A.created_at, prev, week),
            "replies_7d": _count(session, E.at, prev, week, E.kind.in_(REPLY_KINDS)),
            "applied_7d": _count(session, E.at, prev, week, E.kind == "applied"),
            "interviews_7d": _count(session, E.at, prev, week, *interview),
        },
    }
    first_day = local_date(now) - timedelta(days=SERIES_DAYS - 1)
    lo = local_midnight_utc(first_day)

    def times(column, *where):
        return session.scalars(select(column).where(column >= lo, *where)).all()

    series = {
        "applied": _daily(times(E.at, E.kind == "applied"), first_day),
        "matches": _daily(times(A.created_at), first_day),
        "replies": _daily(times(E.at, E.kind.in_(REPLY_KINDS)), first_day),
        "interviews": _daily(times(E.at, *interview), first_day),
    }
    return metrics, series


def owner_name(session: Session, settings) -> str:
    """The saved name, else the first word of the first profile's name, else ''."""
    if settings is not None and (settings.owner_name or "").strip():
        return settings.owner_name.strip()
    first = session.scalar(select(Profile.name).order_by(Profile.id).limit(1))
    words = (first or "").split()
    return words[0] if words else ""


@router.get("/home", response_model=HomeOut)
def home(request: Request, session: Session = Depends(get_session)):
    now = now_utc()
    start, end = local_day_bounds(now)

    def today_count(kind: str) -> int:
        what = func.count(func.distinct(ApplicationEvent.application_id)) if kind == "applied" else func.count()
        return session.scalar(select(what).select_from(ApplicationEvent).where(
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

    # Under the site that sends such a job. One the app also sent (or may have) today is in applied_today already.
    mine: Counter[str] = Counter()
    for app_id, job in session.execute(
            select(Application.id, Job).join(Job, Job.id == Application.job_id).where(Application.id.in_(
                select(ApplicationEvent.application_id).where(
                    ApplicationEvent.kind == "applied", ApplicationEvent.source == "manual",
                    ApplicationEvent.at >= start, ApplicationEvent.at < end)))):
        site = apply_portal(job)
        if not session.scalar(select(ApplicationEvent.id).where(
                ApplicationEvent.application_id == app_id, ApplicationEvent.source == site,
                ApplicationEvent.at >= start, ApplicationEvent.at < end,
                or_(ApplicationEvent.kind == "applied", ApplicationEvent.detail == SUBMIT_UNCONFIRMED)).limit(1)):
            mine[site] += 1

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
            "applied_by_owner": mine[name],
            "daily_apply_cap": cfg.daily_apply_cap if cfg else 25,
            "scanning": bool(scheduler and scheduler.is_scanning(name)),
            "applying": bool(queue and queue.is_applying(name)),
            "queued": queued,
            "queue_wait": ApplyQueue.wait_reason(session, name) if queued else None,
            "last_new": ((state.last_stats if state else None) or {}).get("new", 0),
            "paused": bool(state and state.paused),
            # the queue's earliest next try (after the gap); the wait reason says when it is held instead
            "next_apply_at": state.next_apply_at if state and queued else None,
            "ready_to_queue": len(ready_to_queue(session, name)),
            "funnel": funnel(session, name, start, end),
            "stuck": stuck_text(session, name, now),
        })

    needs_you = session.scalars(
        select(Application).where(Application.status.in_(("needs_answer", "failed")))
        .order_by(Application.updated_at.desc(), Application.id.desc()).limit(10)
        .options(*with_relations())).all()
    needs_counts = dict(session.execute(
        select(Application.status, func.count()).where(Application.status.in_(("needs_answer", "failed")))
        .group_by(Application.status)).all())
    upcoming = session.execute(
        select(Application.id, Job.company, Job.title, Application.interview_at, Application.interview_note)
        .join(Job, Job.id == Application.job_id)
        .where(Application.status == "interview", Application.interview_at > now)
        .order_by(Application.interview_at, Application.id).limit(5)).all()
    settings = session.get(AppSettings, 1)
    metrics, series = _metrics_and_series(session, now)
    today_logs = session.scalars(select(ScanLog).where(ScanLog.at >= start, ScanLog.at < end)).all()
    has_logs = session.scalar(select(ScanLog.id).limit(1)) is not None
    last_synced = session.scalar(select(func.max(ScanLog.at)))

    live = request.app.state.takeovers.live()
    open_app = session.get(Application, live.app_id) if live is not None and live.app_id > 0 else None

    return {
        "takeover": {"id": open_app.id, "title": open_app.job.title, "company": open_app.job.company} if open_app else None,
        "today": {"applied": today_count("applied"), "mails_sent": today_count("mail_sent"),
                  "needs_review": needs_review, "replies": today_count("replied"), "new_matches": new_matches,
                  "scanned": sum(int(log.stats.get("seen", 0) or 0) for log in today_logs) if has_logs else None,
                  "matched": sum(int(log.stats.get("new", 0) or 0) for log in today_logs) if has_logs else None},
        "metrics": metrics,
        "series": series,
        "last_synced_at": last_synced,
        "owner_name": owner_name(session, settings),
        "worker": {"paused": bool(settings and settings.paused), "portals": portals},
        "needs_you": [card(a) for a in needs_you],
        "needs_counts": {s: needs_counts.get(s, 0) for s in ("failed", "needs_answer")},
        "pipeline": {s: counts.get(s, 0) for s in PIPELINE_STATUSES},
        "replies_7d": replies_7d,
        "upcoming": [{"app_id": i, "company": c, "title": t, "interview_at": at, "note": n}
                     for i, c, t, at, n in upcoming],
    }

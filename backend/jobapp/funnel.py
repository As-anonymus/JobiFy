"""What each source's scans did: today's funnel, and the "found plenty, matched nothing" warning."""
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import push
from .models import PortalState, ScanLog

FUNNEL_KEYS = ("seen", "duplicate", "filtered", "new")
STUCK_WINDOW = timedelta(hours=48)
STUCK_MIN_SEEN = 50
STUCK_PUSH_EVERY = timedelta(hours=24)

REASON_LABELS = {
    "blocked": "blocked word or company",
    "too_old": "posted too long ago",
    "work_mode": "work mode",
    "job_type": "job type",
    "company_type": "company type",
    "location": "location",
    "experience": "experience",
    "salary": "salary",
    "keywords": "too few keywords",
    "invite_rules": "invite rules",
}


def sum_logs(logs: list[ScanLog]) -> dict:
    out: dict = {k: 0 for k in FUNNEL_KEYS}
    by: dict[str, int] = {}
    for log in logs:
        stats = log.stats or {}
        for k in FUNNEL_KEYS:
            out[k] += int(stats.get(k, 0) or 0)
        for reason, n in (stats.get("filtered_by") or {}).items():
            by[reason] = by.get(reason, 0) + int(n or 0)
    out["filtered_by"] = dict(sorted(by.items(), key=lambda kv: -kv[1]))
    return out


def _logs(session: Session, portal: str, lo: datetime, hi: datetime | None = None) -> list[ScanLog]:
    q = select(ScanLog).where(ScanLog.portal == portal, ScanLog.at >= lo)
    if hi is not None:
        q = q.where(ScanLog.at < hi)
    return list(session.scalars(q))


def funnel(session: Session, portal: str, start: datetime, end: datetime) -> dict:
    return sum_logs(_logs(session, portal, start, end))


def stuck_text(session: Session, portal: str, now: datetime) -> str | None:
    """A warning when the last 48 h of scans found plenty but matched nothing."""
    total = sum_logs(_logs(session, portal, now - STUCK_WINDOW))
    if total["seen"] < STUCK_MIN_SEEN or total["new"] > 0 or total["filtered"] == 0:
        return None
    top = next(iter(total["filtered_by"]), None)
    why = f" Most were dropped for: {REASON_LABELS.get(top, top)}." if top else ""
    return f"Found {total['seen']} jobs in 2 days but matched none.{why} Check the search profile."


def notify_if_stuck(session: Session, state: PortalState, now: datetime, label: str) -> None:
    """At most one push a day per source; the caller commits."""
    text = stuck_text(session, state.portal, now)
    if text is None:
        return
    if state.stuck_notified_at is not None and now - state.stuck_notified_at < STUCK_PUSH_EVERY:
        return
    state.stuck_notified_at = now
    push.notify("source_stuck", f"{label} matches nothing", text, "/")

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from jobapp import misses
from jobapp.api.applications import REPLY_KINDS
from jobapp.auth import require_owner
from jobapp.companies import company_summary
from jobapp.db import get_session
from jobapp.models import Application, ApplicationEvent, ScanLog
from jobapp.portals.base import SOURCE_LABELS
from jobapp.timeutil import local_date, local_midnight_utc, now_utc

BREAKDOWN_ROWS = 10

router = APIRouter(prefix="/api", tags=["analytics"], dependencies=[Depends(require_owner)])


def _label(portal: str) -> str:
    return SOURCE_LABELS.get(portal, portal.capitalize())


def _cohort(session: Session, lo, hi) -> tuple[dict[int, dict], list]:
    """Applications first applied in [lo, hi), with what became of them (at any time)."""
    first_applied = {}
    for app_id, at in session.execute(
            select(ApplicationEvent.application_id, ApplicationEvent.at)
            .where(ApplicationEvent.kind == "applied", ApplicationEvent.at < hi).order_by(ApplicationEvent.at)):
        first_applied.setdefault(app_id, at)
    ids = [i for i, at in first_applied.items() if lo <= at < hi]
    cohort = {i: {"replied": False, "interview": False, "offer": False} for i in ids}
    for app_id, kind, detail in session.execute(
            select(ApplicationEvent.application_id, ApplicationEvent.kind, ApplicationEvent.detail)
            .where(ApplicationEvent.application_id.in_(ids), ApplicationEvent.kind.in_((*REPLY_KINDS, "status_set")))):
        if app_id not in cohort:
            continue
        if kind in REPLY_KINDS:
            cohort[app_id]["replied"] = True
        elif detail in ("interview", "offer"):
            cohort[app_id][detail] = True
    return cohort, [first_applied[i] for i in ids]


def _rates(cohort: dict[int, dict]) -> dict:
    n = len(cohort)
    if not n:
        return {"reply": None, "interview": None, "offer": None}
    return {k: sum(1 for c in cohort.values() if c[flag]) / n
            for k, flag in (("reply", "replied"), ("interview", "interview"), ("offer", "offer"))}


@router.get("/analytics")
def analytics(weeks: int = Query(4), session: Session = Depends(get_session)):
    if weeks not in (4, 12):
        raise HTTPException(status_code=422, detail="weeks must be 4 or 12")
    today = local_date(now_utc())
    monday = today - timedelta(days=today.weekday())
    first_week = monday - timedelta(weeks=weeks - 1)
    lo, hi = local_midnight_utc(first_week), local_midnight_utc(today + timedelta(days=1))
    prev_lo = lo - (hi - lo)  # equal length to the (partial) current window, ending where it starts

    def bucket(at) -> date:
        d = local_date(at)
        return d - timedelta(days=d.weekday())

    per_week = {first_week + timedelta(weeks=i): {"week_start": first_week + timedelta(weeks=i),
                                                   "applied": 0, "replies": 0} for i in range(weeks)}
    for at in session.scalars(select(ApplicationEvent.at).where(
            ApplicationEvent.at >= lo, ApplicationEvent.at < hi, ApplicationEvent.kind.in_(REPLY_KINDS))):
        row = per_week.get(bucket(at))
        if row is not None:
            row["replies"] += 1

    cohort, applied_at = _cohort(session, lo, hi)
    for at in applied_at:  # first-applied per application, like the cohort
        per_week[bucket(at)]["applied"] += 1
    prev_cohort, _ = _cohort(session, prev_lo, lo)

    # Per source: found from ScanLog; matched from Application.created_at; the rest from the cohort.
    sources: dict[str, dict] = {}

    def row(portal: str) -> dict:
        return sources.setdefault(portal, {"label": _label(portal), "found": None, "matched": 0,
                                           "applied": 0, "replies": 0, "interviews": 0})

    for log in session.scalars(select(ScanLog).where(ScanLog.at >= lo, ScanLog.at < hi)):
        r = row(log.portal)
        r["found"] = (r["found"] or 0) + int((log.stats or {}).get("seen", 0) or 0)
    apps = session.scalars(
        select(Application).options(joinedload(Application.job))
        .where((Application.created_at >= lo) & (Application.created_at < hi) | Application.id.in_(list(cohort)))
    ).unique().all()
    for a in apps:
        if lo <= a.created_at < hi:
            row(a.job.portal)["matched"] += 1
        flags = cohort.get(a.id)
        if flags:
            r = row(a.job.portal)
            r["applied"] += 1
            r["replies"] += flags["replied"]
            r["interviews"] += flags["interview"]

    # Which keywords and company tags lead to replies: the applied cohort, grouped (top BREAKDOWN_ROWS).
    keywords: dict[str, dict] = {}
    tags: dict[str, dict] = {}

    def add(table: dict, label: str, flags: dict) -> None:
        r = table.setdefault(label.lower(), {"label": label, "applied": 0, "replies": 0, "interviews": 0})
        r["applied"] += 1
        r["replies"] += flags["replied"]
        r["interviews"] += flags["interview"]

    for a in apps:
        flags = cohort.get(a.id)
        if not flags:
            continue
        for k in {k.strip().lower(): k.strip() for k in a.matched_keywords or [] if k.strip()}.values():
            add(keywords, k, flags)
        for t in company_summary(session, a.job.company).get("tags") or ["No tag"]:
            add(tags, t, flags)

    def top(table: dict) -> list[dict]:
        return sorted(table.values(), key=lambda r: (-r["applied"], r["label"].lower()))[:BREAKDOWN_ROWS]

    first_log = session.scalar(select(ScanLog.at).order_by(ScanLog.at).limit(1))
    return {
        "weeks": weeks,
        "since_scanlog": local_date(first_log) if first_log else None,
        "per_week": list(per_week.values()),
        "rates": _rates(cohort),
        "prev_rates": _rates(prev_cohort),
        "sources": sorted(sources.values(), key=lambda r: r["label"]),
        "keywords": top(keywords),
        "company_tags": top(tags),
    }


class ApplySuggestion(BaseModel):
    id: str


@router.get("/analytics/filtered")
def filtered(session: Session = Depends(get_session)):
    """Jobs that match the owner's skills but that a profile setting hid, and what to change."""
    return misses.report(session, now_utc())


@router.post("/analytics/filtered/apply")
def apply_suggestion(body: ApplySuggestion, session: Session = Depends(get_session)):
    if misses.apply(session, body.id, now_utc()) is None:
        raise HTTPException(status_code=409, detail="This suggestion is out of date. Refresh and try again.")
    return misses.report(session, now_utc())

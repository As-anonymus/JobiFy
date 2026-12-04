from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session, selectinload

from jobapp.api.schemas import ApplicationCard, ApplicationDetail, ReviewOut, StatusIn, TrackerOut
from jobapp.auth import require_owner
from jobapp.chips import chips_for
from jobapp.db import get_session
from jobapp.models import Application, ApplicationEvent, Job
from jobapp.timeutil import now_utc

router = APIRouter(prefix="/api", tags=["applications"], dependencies=[Depends(require_owner)])

REVIEW_STATUSES = ("matched", "needs_answer")
UNTRACKED_STATUSES = ("matched", "needs_answer", "skipped")
OUTCOME_STATUSES = ("interview", "rejected", "offer")
REPLY_KINDS = ("replied", "replied_probable")


def with_relations():
    return (selectinload(Application.job), selectinload(Application.events), selectinload(Application.profile))


def card(app: Application) -> ApplicationCard:
    return ApplicationCard.model_validate({
        "id": app.id,
        "status": app.status,
        "score": app.score,
        "matched_keywords": app.matched_keywords or [],
        "profile_name": app.profile.name if app.profile else None,
        "chips": chips_for(app.status, [e.kind for e in app.events]),
        "updated_at": app.updated_at,
        "job": app.job,
    }, from_attributes=True)


def detail(app: Application) -> ApplicationDetail:
    events = sorted(app.events, key=lambda e: (e.at, e.id), reverse=True)
    return ApplicationDetail(**card(app).model_dump(), events=events)


def _get(session: Session, app_id: int) -> Application:
    app = session.scalar(select(Application).where(Application.id == app_id).options(*with_relations()))
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    return app


def _change(session: Session, app: Application, allowed: tuple[str, ...], new_status: str,
            kind: str, source: str, event_detail: str = "") -> ApplicationCard:
    if app.status not in allowed:
        raise HTTPException(status_code=409, detail=f"Cannot change from {app.status}")
    now = now_utc()
    app.status = new_status
    app.updated_at = now
    session.add(ApplicationEvent(application_id=app.id, kind=kind, source=source, detail=event_detail, at=now))
    session.commit()
    session.refresh(app)
    return card(_get(session, app.id))


@router.get("/review", response_model=ReviewOut)
def review(session: Session = Depends(get_session)):
    rows = session.scalars(
        select(Application).join(Job).where(Application.status.in_(REVIEW_STATUSES))
        .order_by(Application.score.desc(), Job.posted_at.desc(), Application.id)
        .options(*with_relations())
    ).all()
    return ReviewOut(
        ready=[card(a) for a in rows if a.status == "matched"],
        needs_answer=[card(a) for a in rows if a.status == "needs_answer"],
    )


@router.post("/applications/{app_id}/skip", response_model=ApplicationCard)
def skip(app_id: int, session: Session = Depends(get_session)):
    return _change(session, _get(session, app_id), REVIEW_STATUSES, "skipped", "skipped", "owner")


@router.post("/applications/{app_id}/mark-applied", response_model=ApplicationCard)
def mark_applied(app_id: int, session: Session = Depends(get_session)):
    return _change(session, _get(session, app_id), (*REVIEW_STATUSES, "failed"), "applied", "applied", "manual")


@router.post("/applications/{app_id}/status", response_model=ApplicationCard)
def set_status(app_id: int, body: StatusIn, session: Session = Depends(get_session)):
    return _change(session, _get(session, app_id), ("applied", *OUTCOME_STATUSES), body.status,
                   "status_set", "owner", body.status)


def _has_event(*kinds: str):
    return exists().where(ApplicationEvent.application_id == Application.id, ApplicationEvent.kind.in_(kinds))


@router.get("/applications", response_model=TrackerOut)
def tracker(filter: Literal["all", "replied", "interview", "failed"] = "all", q: str = "",
            session: Session = Depends(get_session)):
    base = select(Application).where(Application.status.not_in(UNTRACKED_STATUSES))
    conditions = {
        "replied": _has_event(*REPLY_KINDS),
        "interview": Application.status == "interview",
        "failed": Application.status == "failed",
    }

    def count(cond=None) -> int:
        stmt = select(func.count()).select_from(base.where(cond).subquery() if cond is not None else base.subquery())
        return session.scalar(stmt)

    counts = {"all": count(), **{k: count(v) for k, v in conditions.items()}}

    stmt = base.join(Job)
    if filter != "all":
        stmt = stmt.where(conditions[filter])
    term = q.strip().lower()
    if term:
        like = f"%{term.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')}%"
        stmt = stmt.where(func.lower(Job.title).like(like, escape="\\") | func.lower(Job.company).like(like, escape="\\"))
    rows = session.scalars(stmt.order_by(Application.updated_at.desc(), Application.id.desc())
                           .options(*with_relations())).all()
    return TrackerOut(items=[card(a) for a in rows], counts=counts)


@router.get("/applications/{app_id}", response_model=ApplicationDetail)
def get_application(app_id: int, session: Session = Depends(get_session)):
    return detail(_get(session, app_id))

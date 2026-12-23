from datetime import timedelta
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session, object_session, selectinload

from jobapp.api.schemas import (
    AnswersIn, ApplicationCard, ApplicationDetail, InterviewIn, QueueLine, ReviewOut, SavedIn, SkipAllIn, StatusIn, TrackerOut,
)
from jobapp.apply_queue import queue_lines
from jobapp.answers import Question, canon, date_kind, norm, record_answer, valid_date_answer, value_for
from jobapp.auth import require_owner
from jobapp.api.mail import mail_out
from jobapp import effort, fit, topics
from jobapp.chips import chips_for
from jobapp.companies import company_summary
from jobapp.db import get_session
from jobapp.models import AnswerEntry, Application, ApplicationEvent, Job, Mail
from jobapp.portals.base import (HANDOFF_KINDS, SUBMIT_UNCONFIRMED, apply_portal, can_queue, found_via_label, is_linkedin_url,
                                 portal_label)
from jobapp.takeover import site_takeover_eligible, takeover_eligible
from jobapp.timeutil import local_tz, now_utc

router = APIRouter(prefix="/api", tags=["applications"], dependencies=[Depends(require_owner)])

REVIEW_STATUSES = ("matched", "needs_answer")
UNTRACKED_STATUSES = ("matched", "needs_answer", "skipped")
# A saved job stays on Review › Saved until it is applied (or the owner unsaves it).
SAVED_STATUSES = ("matched", "needs_answer", "skipped", "failed", "queued")
OUTCOME_STATUSES = ("interview", "rejected", "offer")
REPLY_KINDS = ("replied", "replied_probable")


def with_relations():
    return (selectinload(Application.job), selectinload(Application.events), selectinload(Application.profile),
            selectinload(Application.mail).selectinload(Mail.application).selectinload(Application.job))


def _invite(job: Job) -> dict | None:
    if not job.invite_kind:
        return None
    return {"kind": job.invite_kind, "source": job.invite_source, "form_url": job.invite_form_url,
            "message": job.invite_message or "", "reply_to": job.invite_reply_to}


FIT_STATUSES = (*REVIEW_STATUSES, "queued")  # fit is for deciding; the Tracker doesn't need it


def _twin(app: Application) -> dict | None:
    if app.job.duplicate_of_id is None or app.status not in FIT_STATUSES:
        return None
    twin = object_session(app).get(Job, app.job.duplicate_of_id)
    if twin is None or twin.application is None:
        return None
    return {"title": twin.title, "site": portal_label(twin), "status": twin.application.status}


def card(app: Application) -> ApplicationCard:
    events = sorted(app.events, key=lambda e: (e.at, e.id))
    applied = next((e.at for e in events if e.kind == "applied"), None)
    fit_pct, missing = (fit.fit_for(app.job, *fit.for_session(object_session(app)))
                        if app.status in FIT_STATUSES else (None, []))
    return ApplicationCard.model_validate({
        "id": app.id,
        "status": app.status,
        "score": app.score,
        "matched_keywords": app.matched_keywords or [],
        "profile_name": app.profile.name if app.profile else None,
        "chips": chips_for(app.status, [e.kind for e in app.events]),
        "updated_at": app.updated_at,
        "saved_at": app.saved_at,
        "job": app.job,
        "pending_questions": app.pending_questions or [],
        "last_error": app.last_error or "",
        "has_screenshot": bool(app.screenshot_path),
        "portal_label": portal_label(app.job),
        "invite": _invite(app.job),
        "duplicate_of": _twin(app),
        "found_via": app.job.found_via or "search",
        "found_label": found_via_label(app.job.found_via),
        "applied_at": applied,
        "last_event": events[-1] if events else None,
        "interview_at": app.interview_at,
        "interview_note": app.interview_note,
        "mail": mail_out(app.mail) if app.mail is not None else None,
        "linkedin_unchecked": (app.job.portal == "linkedin" and is_linkedin_url(app.job.external_url)
                               and app.job.link_checked_at is None),
        "effort": effort.of(app),
        "can_takeover": takeover_eligible(app) or site_takeover_eligible(app),
        "company": company_summary(object_session(app), app.job.company),
        "fit": fit_pct,
        "missing_skills": missing,
    }, from_attributes=True)


def detail(app: Application) -> ApplicationDetail:
    events = sorted(app.events, key=lambda e: (e.at, e.id), reverse=True)
    from jobapp.models import PortalMessage

    session = object_session(app)
    messages = session.scalars(select(PortalMessage).where(PortalMessage.application_id == app.id)
                               .order_by(PortalMessage.sent_at.desc(), PortalMessage.id.desc())).all() if session else []
    return ApplicationDetail(**card(app).model_dump(), events=events, messages=messages,
                             description=app.job.description or "")


def _get(session: Session, app_id: int) -> Application:
    app = session.scalar(select(Application).where(Application.id == app_id).options(*with_relations()))
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    return app


def _change(session: Session, app: Application, allowed: tuple[str, ...], new_status: str,
            kind: str, source: str, event_detail: str = "", mutate=None) -> ApplicationCard:
    if app.status not in allowed:
        raise HTTPException(status_code=409, detail=f"Cannot change from {app.status}")
    if mutate is not None:
        mutate(app)
    now = now_utc()
    app.status = new_status
    app.updated_at = now
    if new_status == "queued":  # the owner's own queueing: no quiet-retry wait or count carried over
        app.auto_retries, app.retry_at = 0, None
    session.add(ApplicationEvent(application_id=app.id, kind=kind, source=source, detail=event_detail, at=now))
    session.commit()
    session.refresh(app)
    return card(_get(session, app.id))


_INVITE_BLOCK = {"form": "Fill the recruiter's form", "mail": "Reply to the recruiter by email"}


def _block_invite(app: Application) -> None:
    msg = _INVITE_BLOCK.get(app.job.invite_kind or "")
    if msg:
        raise HTTPException(status_code=409, detail=msg)


def queue_block(app: Application) -> str | None:
    """Why the apply queue cannot take this job, or None when it can."""
    msg = _INVITE_BLOCK.get(app.job.invite_kind or "")
    if msg:
        return msg
    linkedin = app.job.portal == "linkedin"
    if (not linkedin and app.job.external_kind not in (None, *HANDOFF_KINDS)) or not can_queue(app.job):
        return "Apply on company site"
    if app.last_error == SUBMIT_UNCONFIRMED:  # may already be sent: never re-submit
        return "May already be applied — check LinkedIn's Applied jobs"
    if (app.last_error or "").startswith("Submitted"):  # Workday / Greenhouse: Submit was clicked
        return "May already be applied — check your email for a confirmation"
    return None


def ready_to_queue(session: Session, portal: str) -> list[Application]:
    """Review jobs this portal's apply queue can take: what Queue all would queue. A job matched
    before its profile's minimum score was raised waits for the owner's own tap."""
    apps = session.scalars(select(Application).join(Job, Application.job_id == Job.id)
                           .where(Application.status == "matched")
                           .options(selectinload(Application.job), selectinload(Application.profile))).all()
    return [a for a in apps if apply_portal(a.job) == portal and queue_block(a) is None
            and (a.profile is None or a.score >= a.profile.min_score)]


def _kick(request: Request, portal: str, *, now: bool = False) -> None:
    queue = getattr(request.app.state, "apply_queue", None)
    if queue is not None:
        queue.kick(portal, now=now) if now else queue.kick(portal)


@router.get("/review", response_model=ReviewOut)
def review(session: Session = Depends(get_session)):
    rows = session.scalars(
        select(Application).join(Job).where(Application.status.in_(REVIEW_STATUSES))
        .order_by(Application.score.desc(), Job.posted_at.desc(), Application.id)
        .options(*with_relations())
    ).all()
    skipped = session.scalars(
        select(Application).where(Application.status == "skipped")
        .order_by(Application.updated_at.desc(), Application.id.desc()).limit(50)
        .options(*with_relations())
    ).all()
    saved = session.scalars(
        select(Application).where(Application.saved_at.is_not(None), Application.status.in_(SAVED_STATUSES))
        .order_by(Application.saved_at.desc(), Application.id.desc()).options(*with_relations())
    ).all()
    return ReviewOut(
        ready=[card(a) for a in rows if a.status == "matched"],
        needs_answer=[card(a) for a in rows if a.status == "needs_answer"],
        skipped=[card(a) for a in skipped],
        saved=[card(a) for a in saved],
    )


@router.put("/applications/{app_id}/saved", response_model=ApplicationCard)
def set_saved(app_id: int, body: SavedIn, session: Session = Depends(get_session)):
    """Save a job to apply to later by hand (or take it off the list). Nothing else about it changes."""
    app = _get(session, app_id)
    if body.saved and app.saved_at is None:
        app.saved_at = now_utc()
    elif not body.saved:
        app.saved_at = None
    session.commit()
    return card(app)


@router.put("/applications/{app_id}/interview", response_model=ApplicationCard)
def set_interview(app_id: int, body: InterviewIn, session: Session = Depends(get_session)):
    """Set or clear the interview date. A naive time is the owner's local time; it is stored as UTC."""
    app = _get(session, app_id)
    if app.status != "interview":
        raise HTTPException(status_code=409, detail="Only an application in Interview has an interview date")
    at = body.interview_at
    if at is not None and at.tzinfo is None:
        at = at.replace(tzinfo=local_tz())
    app.interview_at = at
    note = (body.note or "").strip()
    app.interview_note = note or None
    app.updated_at = now_utc()
    session.commit()
    return card(_get(session, app_id))


@router.post("/applications/{app_id}/skip", response_model=ApplicationCard)
def skip(app_id: int, session: Session = Depends(get_session)):
    app = _get(session, app_id)
    # A queued job (not yet picked up by the robot) can be skipped too; Undo puts it back in the queue.
    return _change(session, app, (*REVIEW_STATUSES, "failed", "queued"), "skipped", "skipped", "owner",
                   event_detail=FROM_QUEUE if app.status == "queued" else "")


@router.post("/applications/skip-all")
def skip_all(body: SkipAllIn, session: Session = Depends(get_session)):
    """Home's Skip all: every Failed (or every Needs answer) job goes to Skipped, one event each."""
    now = now_utc()
    apps = session.scalars(select(Application).where(Application.status == body.status)).all()
    for app in apps:
        app.status, app.updated_at = "skipped", now
        session.add(ApplicationEvent(application_id=app.id, kind="skipped", source="owner",
                                     detail="skip all", at=now))
    session.commit()
    return {"skipped": len(apps)}


UNSKIP_WINDOW = timedelta(minutes=10)
FROM_QUEUE = "from the queue"


@router.post("/applications/{app_id}/unskip", response_model=ApplicationCard)
def unskip(app_id: int, session: Session = Depends(get_session)):
    app = _get(session, app_id)
    latest = max(app.events, key=lambda e: (e.at, e.id), default=None)
    if (app.status != "skipped" or latest is None or latest.kind != "skipped" or latest.source != "owner"
            or now_utc() - latest.at > UNSKIP_WINDOW):
        raise HTTPException(status_code=409, detail="Can't undo")
    restored = "queued" if latest.detail == FROM_QUEUE else "needs_answer" if app.pending_questions else "matched"
    return _change(session, app, ("skipped",), restored, "unskipped", "owner")


@router.post("/applications/{app_id}/mark-applied", response_model=ApplicationCard)
def mark_applied(app_id: int, session: Session = Depends(get_session)):
    app = _get(session, app_id)
    # A saved job may have been skipped before the owner applied to it by hand.
    allowed = (*REVIEW_STATUSES, "failed", *(("skipped",) if app.saved_at else ()))
    return _change(session, app, allowed, "applied", "applied", "manual")


@router.post("/applications/{app_id}/status", response_model=ApplicationCard)
def set_status(app_id: int, body: StatusIn, session: Session = Depends(get_session)):
    app = _get(session, app_id)
    if body.status == "applied":  # Undo of an outcome only
        return _change(session, app, OUTCOME_STATUSES, "applied", "status_set", "owner", "applied")
    return _change(session, app, ("applied", *OUTCOME_STATUSES), body.status,
                   "status_set", "owner", body.status)


@router.post("/applications/{app_id}/apply", response_model=ApplicationCard)
def apply(app_id: int, request: Request, session: Session = Depends(get_session)):
    app = _get(session, app_id)
    block = queue_block(app)
    if block:
        raise HTTPException(status_code=409, detail=block)
    result = _change(session, app, ("matched", "failed"), "queued", "queued", "owner",
                     mutate=lambda a: setattr(a, "priority", True))
    _kick(request, apply_portal(app.job))
    return result


@router.post("/portals/{portal}/queue-ready")
def queue_ready(portal: str, request: Request, session: Session = Depends(get_session)):
    """Queue all: every Review job this portal can apply itself. Cap, gaps, hours and Pause still apply."""
    now = now_utc()
    apps = ready_to_queue(session, portal)
    for app in apps:
        app.status, app.updated_at = "queued", now
        session.add(ApplicationEvent(application_id=app.id, kind="queued", source="owner",
                                     detail="queue all", at=now))
    session.commit()
    if apps:
        _kick(request, portal)
    return {"queued": len(apps)}


def _join_entry(session: Session, q: Question, value: str, same_as: int | None) -> bool:
    """"Same as" kept as offered: the question becomes an alias of that entry instead of a new entry.
    Changed before saving (or the entry is gone): False, and the answer is saved the usual way."""
    entry = session.get(AnswerEntry, same_as) if same_as is not None else None
    offered = value_for(entry, q) if entry is not None else None
    if offered is None:
        return False
    shown = ", ".join(offered.value) if isinstance(offered.value, tuple) else offered.value
    if shown != value:
        return False
    key = canon(q.text)
    if key not in [canon(a) for a in entry.aliases or []]:
        entry.aliases = [*(entry.aliases or []), key]
    session.flush()
    return True


@router.post("/applications/{app_id}/answers", response_model=ApplicationCard)
def answer(app_id: int, body: AnswersIn, request: Request, session: Session = Depends(get_session)):
    app = _get(session, app_id)
    _block_invite(app)
    if app.status != "needs_answer":
        raise HTTPException(status_code=409, detail=f"Cannot change from {app.status}")
    pending = {q["text"]: q for q in app.pending_questions or []}
    if set(pending) - {item.question for item in body.answers}:
        raise HTTPException(status_code=422, detail="Every pending question needs an answer")
    items = []
    for item in body.answers:
        q = pending.get(item.question)
        if q is None:
            raise HTTPException(status_code=422, detail=f"Unknown question: {item.question}")
        value = ", ".join(item.answer) if isinstance(item.answer, list) else item.answer
        question = Question(q["text"], q.get("kind", "text"), tuple(q.get("options") or ()))
        if question.kind == "date" and not valid_date_answer(question, value):
            shape = {"date": "YYYY-MM-DD", "month": "YYYY-MM", "year": "YYYY"}[date_kind(question)]
            raise HTTPException(status_code=422, detail=f"'{q['text']}' needs a date as {shape}")
        items.append((question, value, item))
    for q, value, item in items:
        if not _join_entry(session, q, value, item.same_as):
            record_answer(session, q, value)
        if item.always and norm(value) in ("yes", "no") and (topic := topics.for_question(session, q)):
            topics.confirm(session, topic, value)

    def requeue(a: Application) -> None:
        a.pending_questions = []
        a.priority = True

    result = _change(session, app, ("needs_answer",), "queued", "answered", "owner", mutate=requeue)
    _kick(request, apply_portal(app.job), now=True)  # the owner just answered: apply at once, not after the gap
    return result


@router.get("/applications/{app_id}/screenshot")
def screenshot(app_id: int, request: Request, session: Session = Depends(get_session)):
    app = _get(session, app_id)
    if not app.screenshot_path:
        raise HTTPException(status_code=404, detail="No screenshot")
    path = Path(app.screenshot_path).resolve()
    if not path.is_relative_to(request.app.state.settings.data_dir.resolve()) or not path.is_file():
        raise HTTPException(status_code=404, detail="No screenshot")
    return FileResponse(path, media_type="image/png")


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
    lines = queue_lines(session, list(rows))
    items = [card(a) for a in rows]
    for item in items:
        if item.id in lines:
            item.queue = QueueLine(**lines[item.id])
    return TrackerOut(items=items, counts=counts)


@router.get("/applications/{app_id}", response_model=ApplicationDetail)
def get_application(app_id: int, session: Session = Depends(get_session)):
    return detail(_get(session, app_id))

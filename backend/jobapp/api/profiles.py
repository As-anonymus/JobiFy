from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from jobapp.api.schemas import ProfileIn, ProfileOut
from jobapp.auth import require_owner
from jobapp.db import get_session
from jobapp.models import ApplicationEvent, Profile
from jobapp.timeutil import now_utc

router = APIRouter(prefix="/api/profiles", tags=["profiles"], dependencies=[Depends(require_owner)])


def _get_active(session: Session, profile_id: int) -> Profile:
    profile = session.get(Profile, profile_id)
    if profile is None or profile.archived:
        raise HTTPException(status_code=404, detail="Profile not found")
    return profile


@router.get("", response_model=list[ProfileOut])
def list_profiles(session: Session = Depends(get_session)):
    return session.scalars(select(Profile).where(Profile.archived.is_(False)).order_by(Profile.id)).all()


@router.post("", response_model=ProfileOut, status_code=201)
def create_profile(body: ProfileIn, session: Session = Depends(get_session)):
    profile = Profile(**body.model_dump())
    session.add(profile)
    session.commit()
    return profile


@router.get("/{profile_id}", response_model=ProfileOut)
def get_profile(profile_id: int, session: Session = Depends(get_session)):
    return _get_active(session, profile_id)


# The sites with an apply robot, and how far back Review jobs are picked up when auto-apply is switched on.
QUEUE_PORTALS = ("naukri", "workday", "greenhouse", "instahyre", "linkedin")
CATCH_UP_DAYS = 7


def queue_waiting(session: Session, profile: Profile, portals: list[str]) -> dict[str, int]:
    """Auto-apply was just switched on for `portals`: queue this profile's Review jobs there that the
    robot would have queued had it been on (score at or above the minimum, no invite or company-site
    link, not a duplicate of a job already acted on), found in the last CATCH_UP_DAYS days."""
    from jobapp.api.applications import ready_to_queue

    now = now_utc()
    since = now - timedelta(days=CATCH_UP_DAYS)
    queued: dict[str, int] = {}
    for portal in portals:
        apps = [a for a in ready_to_queue(session, portal)
                if a.profile_id == profile.id and a.job.duplicate_of_id is None
                and a.created_at is not None and _aware(a.created_at, now) >= since]
        for app in apps:
            app.status, app.updated_at = "queued", now
            session.add(ApplicationEvent(application_id=app.id, kind="queued", source="owner",
                                         detail="auto-apply switched on", at=now))
        if apps:
            queued[portal] = len(apps)
    session.commit()
    return queued


def _aware(dt, now):
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=now.tzinfo)


@router.put("/{profile_id}", response_model=ProfileOut)
def update_profile(profile_id: int, body: ProfileIn, request: Request, session: Session = Depends(get_session)):
    profile = _get_active(session, profile_id)
    before = {p: profile.auto_apply_for(p) for p in QUEUE_PORTALS}
    for key, value in body.model_dump().items():
        setattr(profile, key, value)
    session.commit()
    switched_on = [p for p in QUEUE_PORTALS if profile.auto_apply_for(p) and not before[p]]
    queued = queue_waiting(session, profile, switched_on) if switched_on else {}
    queue = getattr(request.app.state, "apply_queue", None)
    for portal in queued:
        if queue is not None:
            queue.kick(portal)
    out = ProfileOut.model_validate(profile)
    out.queued_from_review = sum(queued.values())
    return out


@router.delete("/{profile_id}", status_code=204)
def archive_profile(profile_id: int, session: Session = Depends(get_session)):
    _get_active(session, profile_id).archived = True
    session.commit()
    return Response(status_code=204)

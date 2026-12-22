from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from jobapp import net
from jobapp.scanner import CREDIT_MESSAGE, STOPPED_PREFIX
from jobapp.api.schemas import AppSettingsIn, AppSettingsOut, PortalSettingsIn, PortalSettingsOut
from jobapp.auth import require_owner
from jobapp.db import get_session
from jobapp.models import (PORTALS, SOURCE_PORTALS, AppSettings, GreenhouseCompany, PortalSettings, PortalState,
                           WorkdayCompany)

router = APIRouter(prefix="/api", tags=["settings"], dependencies=[Depends(require_owner)])


def _portal_settings(session: Session, portal: str) -> PortalSettings:
    ps = session.get(PortalSettings, portal) if portal in PORTALS else None
    if ps is None:
        raise HTTPException(status_code=404, detail="Unknown portal")
    return ps


def _app_settings(session: Session) -> AppSettings:
    return session.get(AppSettings, 1)


@router.get("/settings/portals/{portal}", response_model=PortalSettingsOut)
def get_portal_settings(portal: str, session: Session = Depends(get_session)):
    return _portal_settings(session, portal)


@router.put("/settings/portals/{portal}", response_model=PortalSettingsOut)
def put_portal_settings(portal: str, body: PortalSettingsIn, session: Session = Depends(get_session)):
    ps = _portal_settings(session, portal)
    for key, value in body.model_dump().items():
        setattr(ps, key, value)
    session.commit()
    return ps


@router.get("/settings/app", response_model=AppSettingsOut)
def get_app_settings(session: Session = Depends(get_session)):
    return _app_settings(session)


@router.put("/settings/app", response_model=AppSettingsOut)
def put_app_settings(body: AppSettingsIn, session: Session = Depends(get_session)):
    s = _app_settings(session)
    s.daily_mail_cap = body.daily_mail_cap
    s.tailor_enabled = body.tailor_enabled
    if body.owner_name is not None:
        s.owner_name = body.owner_name.strip()
    if body.mail_enabled is not None:
        s.mail_enabled = body.mail_enabled
    if body.followup_days is not None:
        s.followup_days = body.followup_days
    if body.followup_template is not None:
        s.followup_template = body.followup_template.strip() or None
    session.commit()
    return s


@router.post("/pause", status_code=204)
def pause(request: Request, session: Session = Depends(get_session)):
    _app_settings(session).paused = True
    session.commit()
    scheduler = getattr(request.app.state, "scheduler", None)
    if scheduler is not None:
        scheduler.halt()  # a scan already running stops now, not when it finishes
    return Response(status_code=204)


@router.post("/resume", status_code=204)
def resume(request: Request, session: Session = Depends(get_session)):
    _app_settings(session).paused = False
    # Resume also clears a stopped portal (the apply queue's circuit breaker, or a scan error);
    # a login wall stays until the owner logs in.
    for state in session.scalars(select(PortalState).where(PortalState.health.in_(("error", net.OFFLINE)))):
        state.health, state.last_error = "ok", ""
    session.commit()
    queue = request.app.state.apply_queue
    if queue is not None:
        for portal in request.app.state.portals:
            if portal not in SOURCE_PORTALS or portal == "linkedin":  # other sources have no apply queue
                queue.kick(portal)
    return Response(status_code=204)


@router.post("/portals/{portal}/scan", status_code=202)
async def scan_portal(portal: str, request: Request):
    if portal not in request.app.state.portals:
        raise HTTPException(status_code=404, detail="Unknown portal")
    scheduler = request.app.state.scheduler
    if scheduler is None:
        raise HTTPException(status_code=503, detail="Scheduler is not running")
    reason = scheduler.scan_now(portal)
    return {"started": reason == "started", "reason": reason}


@router.post("/portals/{portal}/retry", status_code=202)
async def retry_portal(portal: str, request: Request, session: Session = Depends(get_session)):
    """Try again: clear the site's error (a login wall stays until the owner signs in), let companies held after
    a lost connection be read again, scan now and kick the applies."""
    if portal not in request.app.state.portals:
        raise HTTPException(status_code=404, detail="Unknown portal")
    state = _source_state(session, portal)
    if state.last_error == CREDIT_MESSAGE:
        return {"started": False, "reason": "credit"}
    if state.health in ("error", net.OFFLINE):
        state.health, state.last_error = "ok", ""
    for model in {"workday": (WorkdayCompany,), "greenhouse": (GreenhouseCompany,)}.get(portal, ()):
        for company in session.scalars(select(model).where(
                or_(model.last_error.contains("navigation failed"), model.last_error.contains("network error")))):
            company.fail_streak, company.next_scan_at, company.last_error = 0, None, ""
    session.commit()
    queue, scheduler = request.app.state.apply_queue, request.app.state.scheduler
    if queue is not None and (portal not in SOURCE_PORTALS or portal == "linkedin"):
        queue.kick(portal)
    reason = scheduler.scan_now(portal) if scheduler is not None else "off"
    return {"started": reason == "started", "reason": reason}


@router.post("/portals/{portal}/login-ok", status_code=204)
def login_ok(portal: str, request: Request, session: Session = Depends(get_session)):
    _portal_settings(session, portal)
    state = session.get(PortalState, portal)
    if state is None:
        state = PortalState(portal=portal)
        session.add(state)
    state.health, state.last_error = "ok", ""
    session.commit()
    queue = request.app.state.apply_queue
    if queue is not None:
        queue.kick(portal)
    return Response(status_code=204)


def _source_state(session: Session, portal: str) -> PortalState:
    if portal not in (*PORTALS, *SOURCE_PORTALS):
        raise HTTPException(status_code=404, detail="Unknown portal")
    state = session.get(PortalState, portal)
    if state is None:
        state = PortalState(portal=portal)
        session.add(state)
    return state


@router.post("/portals/{portal}/pause", status_code=204)
def pause_portal(portal: str, request: Request, session: Session = Depends(get_session)):
    _source_state(session, portal).paused = True
    session.commit()
    scheduler = getattr(request.app.state, "scheduler", None)
    if scheduler is not None:
        scheduler.halt(portal)
    return Response(status_code=204)


@router.post("/portals/{portal}/resume", status_code=204)
def resume_portal(portal: str, request: Request, session: Session = Depends(get_session)):
    state = _source_state(session, portal)
    state.paused = False
    # Resume on a source's card also clears that source's apply stop ("Stopped after N failures in a
    # row"); a scan error clears itself on the next good scan, and a login wall stays until login.
    if state.health == "error" and (state.last_error or "").startswith(STOPPED_PREFIX):
        state.health, state.last_error = "ok", ""
    session.commit()
    queue = request.app.state.apply_queue
    if queue is not None and portal in request.app.state.portals and (portal not in SOURCE_PORTALS or portal == "linkedin"):
        queue.kick(portal)
    return Response(status_code=204)

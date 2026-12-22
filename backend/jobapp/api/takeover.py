"""Take over endpoints: start, done, cancel, and the live stream (WebSocket, owner-only)."""
from __future__ import annotations

import asyncio
import json
import logging
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from sqlalchemy import select
from sqlalchemy.orm import Session

from jobapp.api.applications import _get, _kick
from jobapp.auth import require_owner, signed_in
from jobapp.db import get_session
from jobapp.host import MACHINE
from jobapp.models import Application, ApplicationEvent
from jobapp.portal_signin import SIGN_IN, portal_for
from jobapp.portals.base import apply_portal
from jobapp.resume_versions import resume_for
from jobapp.site_fill import SiteFiller
from jobapp.takeover import (SITE_PORTAL, TakeoverRegistry, TakeoverSession, host_allowed, site_hosts, site_takeover_eligible,
                             takeover_eligible)
from jobapp.timeutil import now_utc

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["takeover"])

CLOSE_UNAUTHENTICATED = 4401
CLOSE_BAD_ORIGIN = 4403


def _cancel_waiting(engine, registry: TakeoverRegistry, app_id: int, reason: str = "cancel") -> None:
    """End a session by the owner's (or a dropped socket's) cancel: a queued one never started, so the
    application goes straight back; a running one is told to stop and its apply records the result."""
    sess = registry.get(app_id)
    if sess is None:
        return
    with Session(engine) as db:
        app = db.get(Application, app_id)
        if app is not None and app.status == "takeover_queued":
            now = now_utc()
            app.status, app.updated_at, app.priority = sess.prior_status, now, False
            db.add(ApplicationEvent(application_id=app_id, kind="takeover_ended", source="owner",
                                    detail=reason, at=now))
            db.commit()
            registry.drop(app_id)
            sess.close(app.status, reason)
            return
    sess.cancel()


@router.post("/applications/{app_id}/takeover", status_code=202, dependencies=[Depends(require_owner)])
async def start(app_id: int, request: Request, session: Session = Depends(get_session)) -> dict:
    app = _get(session, app_id)
    site = site_takeover_eligible(app)
    if not site and not takeover_eligible(app):
        raise HTTPException(status_code=409, detail="Take over isn't available for this application")
    registry: TakeoverRegistry = request.app.state.takeovers
    if registry.live() is not None:
        raise HTTPException(status_code=409, detail="Another take over is already live")
    engine = request.app.state.engine
    if site:
        return _start_site(request, session, app, registry, engine)
    sess = TakeoverSession(app.id, apply_portal(app.job), prior_status=app.status,
                           resume_path=resume_for(session, app.job_id, request.app.state.settings),
                           on_abandon=lambda: _cancel_waiting(engine, registry, app_id, "cancel"))
    registry.add(sess)
    now = now_utc()
    app.status, app.priority, app.updated_at = "takeover_queued", True, now
    session.add(ApplicationEvent(application_id=app.id, kind="takeover_queued", source="owner", at=now))
    session.commit()
    sess.arm_abandon()  # nobody ever opening the stream must not hold the portal forever
    # A scan holds the portal's browser for up to its timeout (a Workday scan: many tenants, live 2026-12-19 the
    # owner waited on one): stop it now; jobs it had not stored yet are found again by the next scan.
    scanner = getattr(request.app.state, "scheduler", None)
    if scanner is not None and scanner.is_scanning(sess.portal):
        scanner.halt(sess.portal)
    _kick(request, sess.portal, now=True)  # a take-over never waits for the pacing gap
    return {"status": "takeover_queued"}


def _start_site(request: Request, session: Session, app: Application, registry: TakeoverRegistry, engine) -> dict:
    """A company-site job: no apply queue, no adapter. The page opens at once and the owner drives it."""
    app_id = app.id
    sess = TakeoverSession(app_id, SITE_PORTAL, prior_status=app.status, site=True,
                           allowed_hosts=site_hosts(app.job.external_url or ""),
                           resume_path=resume_for(session, app.job_id, request.app.state.settings),
                           url=app.job.external_url,
                           on_abandon=lambda: _cancel_waiting(engine, registry, app_id, "cancel"))
    sess.filler = SiteFiller(lambda: Session(engine), company=app.job.company,
                             email=request.app.state.settings.owner_email, resume=sess.resume_path,
                             frame_ok=lambda url: host_allowed(SITE_PORTAL, url, sess.allowed_hosts), touch=sess.touch)
    registry.add(sess)
    now = now_utc()
    app.status, app.priority, app.updated_at = "takeover", True, now
    session.add(ApplicationEvent(application_id=app_id, kind="takeover_queued", source="owner", at=now))
    session.commit()
    sess.arm_abandon()
    asyncio.get_running_loop().create_task(request.app.state.site_takeover.run(app_id, sess))
    return {"status": "takeover"}


@router.post("/portals/{portal}/sign-in", status_code=202, dependencies=[Depends(require_owner)])
async def sign_in(portal: str, request: Request) -> dict:
    """Sign in to a site from the phone: its login page in the app's own window, streamed like Take over."""
    if portal not in SIGN_IN:
        raise HTTPException(status_code=404, detail="Sign-in isn't available for this site")
    registry: TakeoverRegistry = request.app.state.takeovers
    if registry.live() is not None:
        raise HTTPException(status_code=409, detail="A take over or sign-in is already open; finish it first")
    sid = SIGN_IN[portal][0]
    engine = request.app.state.engine
    sess = TakeoverSession(sid, portal, prior_status="",
                           on_abandon=lambda: _cancel_waiting(engine, registry, sid, "cancel"))
    registry.add(sess)
    sess.arm_abandon()
    asyncio.get_running_loop().create_task(request.app.state.portal_sign_in.run(portal, sess))
    return {"id": sid}


@router.post("/takeover/{app_id}/mac-screen", status_code=204, dependencies=[Depends(require_owner)])
async def mac_screen(app_id: int, request: Request) -> Response:
    """Work in the real Chrome window on this computer (at it, or from the phone through Screen Sharing)
    instead of the live view: the window is un-hidden and brought to the front, and the session stays open
    while the live view is closed. For a job the window is also made full size."""
    signing_in = portal_for(app_id) is not None
    sess = request.app.state.takeovers.get(app_id)
    if sess is None or sess.ended:
        raise HTTPException(status_code=409, detail=f"This {'sign-in' if signing_in else 'take over'} has ended; start it again")
    browser = getattr(request.app.state, "browser", None)
    if not signing_in:
        try:
            await sess.open_window(browser)
        except RuntimeError:
            raise HTTPException(status_code=409, detail="The page isn't open yet. Try again in a moment.") from None
        return Response(status_code=204)
    await sess.use_mac_screen()
    if browser is not None and hasattr(browser, "show"):
        await browser.show(sess.portal)  # the robot's Chrome hides itself: un-hide it, in front
    return Response(status_code=204)


@router.post("/takeover/{app_id}/fill", dependencies=[Depends(require_owner)])
async def fill(app_id: int, request: Request) -> dict:
    """Fill the company's form on the page now open from the saved answers. Never presses Next or Submit."""
    sess = request.app.state.takeovers.get(app_id)
    if sess is None or not sess.is_live:
        raise HTTPException(status_code=409, detail="This take over has ended; start it again")
    try:
        return await sess.fill()
    except RuntimeError:
        raise HTTPException(status_code=409, detail="The page isn't open yet. Try again in a moment.") from None


@router.post("/takeover/{app_id}/own-browser", status_code=204, dependencies=[Depends(require_owner)])
async def own_browser(app_id: int, request: Request) -> Response:
    """The owner opened the company's page in this device's own browser: keep the session open until they come
    back and say whether they submitted it. Company-site jobs only (the others are signed in on this computer)."""
    sess = request.app.state.takeovers.get(app_id)
    if sess is None or not sess.is_live:
        raise HTTPException(status_code=409, detail="This take over has ended; start it again")
    if not sess.site:
        raise HTTPException(status_code=409, detail=f"This site is signed in on the {MACHINE}: finish it there")
    await sess.use_own_browser()
    return Response(status_code=204)


@router.post("/takeover/{app_id}/done", status_code=204, dependencies=[Depends(require_owner)])
async def done(app_id: int, request: Request) -> Response:
    sess = request.app.state.takeovers.get(app_id)
    if sess is not None:
        if not sess.is_live:
            raise HTTPException(status_code=409, detail="Not live yet")
        sess.done()
    return Response(status_code=204)


@router.post("/takeover/{app_id}/cancel", status_code=204, dependencies=[Depends(require_owner)])
async def cancel(app_id: int, request: Request) -> Response:
    _cancel_waiting(request.app.state.engine, request.app.state.takeovers, app_id)
    return Response(status_code=204)


def _origin_ok(ws: WebSocket) -> bool:
    """A browser always sends Origin on a WebSocket; it must be this server's own address."""
    origin = ws.headers.get("origin")
    if not origin:
        return False
    allowed = {ws.headers.get("host", "").lower(), ws.headers.get("x-forwarded-host", "").lower(),
               urlparse(ws.app.state.settings.public_base_url).netloc.lower()}
    allowed.discard("")
    parsed = urlparse(origin)
    scheme = "https" if ws.url.scheme == "wss" else "http"
    forwarded = ws.headers.get("x-forwarded-proto", "").lower()
    ok_schemes = {scheme, forwarded, urlparse(ws.app.state.settings.public_base_url).scheme.lower()} - {""}
    return parsed.netloc.lower() in allowed and parsed.scheme.lower() in ok_schemes


@router.websocket("/takeover/{app_id}/stream")
async def stream(ws: WebSocket, app_id: int) -> None:
    await ws.accept()  # accepted first so the phone can read the close code
    if not signed_in(ws):
        await ws.close(code=CLOSE_UNAUTHENTICATED)
        return
    if not _origin_ok(ws):
        await ws.close(code=CLOSE_BAD_ORIGIN)
        return
    sess = ws.app.state.takeovers.get(app_id)
    if sess is None:
        with Session(ws.app.state.engine) as db:
            app = db.get(Application, app_id)
            status = app.status if app is not None else ""
            last = db.scalar(select(ApplicationEvent).where(
                ApplicationEvent.application_id == app_id, ApplicationEvent.kind == "takeover_ended")
                .order_by(ApplicationEvent.id.desc()).limit(1))
            detail = last.detail if last is not None else ""
            reason = "restart" if "restart" in detail else (
                detail if detail in ("done", "cancel", "timeout") else "cancel")
        await ws.send_json({"type": "state", "state": "ended", "reason": reason, "status": status})
        await ws.close()
        return

    q = sess.subscribe()

    async def send_loop() -> None:
        while True:
            msg = await q.get()
            await ws.send_text(json.dumps(msg))
            if msg.get("type") == "state" and msg.get("state") == "ended":
                return

    async def receive_loop() -> None:
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                return
            raw = message.get("text")
            if raw is None:  # a binary frame: ignore it, keep the socket
                continue
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            await sess.handle_input(msg)

    sender = asyncio.create_task(send_loop())
    receiver = asyncio.create_task(receive_loop())
    try:
        await asyncio.wait({sender, receiver}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for t in (sender, receiver):
            t.cancel()
        sess.unsubscribe(q)
        try:
            await ws.close()
        except Exception:
            pass

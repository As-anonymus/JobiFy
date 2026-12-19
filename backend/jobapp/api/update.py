"""App updates (owner only): the status panel in Profile, a manual check, and Update & restart."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from jobapp.auth import require_owner
from jobapp.db import get_session
from jobapp.models import Application
from jobapp.updater import UpdateRefused

router = APIRouter(prefix="/api/update", tags=["update"], dependencies=[Depends(require_owner)])

IN_FLIGHT = ("applying", "takeover", "takeover_queued")


def _updater(request: Request):
    return request.app.state.updater


@router.get("")
def get_status(request: Request):
    return _updater(request).status()


@router.post("/check")
async def check(request: Request):
    up = _updater(request)
    await asyncio.to_thread(up.fetch)
    return up.status()


@router.post("/start", status_code=202)
async def start(request: Request, session: Session = Depends(get_session)):
    up = _updater(request)
    queue = request.app.state.apply_queue
    busy = session.scalar(select(func.count()).select_from(Application).where(Application.status.in_(IN_FLIGHT)))
    if busy or (queue is not None and queue.any_applying()):
        raise HTTPException(409, "An application is being sent or a Take over is open. Try again when it's done.")
    await asyncio.to_thread(up.fetch)
    port = request.url.port or 8000
    try:
        return up.start(f"http://127.0.0.1:{port}/api/health")
    except UpdateRefused as e:
        raise HTTPException(409, str(e)) from e

"""Backups (owner only): the last one, back up now, the optional second folder, and going back to an earlier day."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from jobapp.api.update import IN_FLIGHT
from jobapp.auth import require_owner
from jobapp.backup import BackupError
from jobapp.db import get_session
from jobapp.models import Application

router = APIRouter(prefix="/api/backups", tags=["backups"], dependencies=[Depends(require_owner)])
SCAN_STOP_SECONDS = 20


class FolderIn(BaseModel):
    folder: str | None = Field(default=None, max_length=1000)


@router.get("")
def status(request: Request) -> dict:
    return request.app.state.backups.status()


@router.post("")
def back_up_now(request: Request) -> dict:
    try:
        request.app.state.backups.run()
    except Exception:
        raise HTTPException(500, request.app.state.backups.error) from None
    return request.app.state.backups.status()


@router.put("/folder")
def set_folder(body: FolderIn, request: Request) -> dict:
    try:
        request.app.state.backups.set_folder(body.folder)
    except BackupError as e:
        raise HTTPException(422, str(e)) from e
    return request.app.state.backups.status()


@router.post("/{name}/restore")
async def restore(name: str, request: Request, session: Session = Depends(get_session)) -> dict:
    state = request.app.state
    busy = session.scalar(select(func.count()).select_from(Application).where(Application.status.in_(IN_FLIGHT)))
    session.close()
    if busy or state.updater.busy() or (state.apply_queue is not None and state.apply_queue.any_applying()):
        raise HTTPException(409, "An application is being sent or an update is running. Try again when it's done.")
    if state.scheduler is not None:  # no scan may write old rows into the restored data
        state.scheduler.halt()
        try:
            async with asyncio.timeout(SCAN_STOP_SECONDS):
                while any(state.scheduler.is_scanning(p) for p in state.portals):
                    await asyncio.sleep(0.1)
        except TimeoutError:
            raise HTTPException(409, "A scan is still finishing. Try again in a minute.") from None
    try:
        return await asyncio.to_thread(state.backups.restore, name)
    except BackupError as e:
        raise HTTPException(409, str(e)) from e

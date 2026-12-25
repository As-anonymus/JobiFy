"""First start of the installed app: the PIN, then what is still missing (resume, search, sites, Gmail)."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from urllib.parse import unquote

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from jobapp.account import Account, AccountError, Locked
from jobapp.answers import get_owner_name
from jobapp.api.resume_versions import read_resume
from jobapp.auth import LOCAL_HOSTS, require_owner
from jobapp.db import get_session
from jobapp.gmail import gmail_connected
from jobapp.host import MACHINE
from jobapp.models import AnswerEntry, Application, AppSettings, Profile
from jobapp.resume_versions import add_upload

router = APIRouter(tags=["setup"])


class SetupIn(BaseModel):
    email: str
    pin: str
    first_name: str = ""
    last_name: str = ""


class PinIn(BaseModel):
    pin: str


class PinChange(BaseModel):
    current: str
    new: str


def _account(request: Request) -> Account:
    account = request.app.state.account
    if account is None:
        raise HTTPException(status_code=409, detail="This JobiFy signs in with Google")
    return account


def _on_this_computer(request: Request) -> bool:
    """The page is open on the computer JobiFy runs on, not on a phone or through another site's address."""
    return request.url.hostname in LOCAL_HOSTS and not any(
        h in request.headers for h in ("x-forwarded-for", "x-forwarded-host", "forwarded"))


def _sign_in(request: Request, account: Account) -> None:
    request.session.clear()
    request.session["user"], request.session["v"] = account.email, account.version


@router.get("/api/setup")
def state(request: Request) -> dict:
    """Before sign-in, so it says only which screen to show."""
    account = request.app.state.account
    return {"mode": "google" if account is None else "pin", "needs_setup": account is not None and not account.exists(),
            "here": _on_this_computer(request)}


@router.post("/api/setup", status_code=204)
def create(body: SetupIn, request: Request, session: Session = Depends(get_session)) -> Response:
    account = _account(request)
    if not _on_this_computer(request):
        raise HTTPException(status_code=403, detail=f"Set JobiFy up on the {MACHINE} it runs on")
    try:
        account.create(body.email, body.pin)
    except AccountError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    request.app.state.settings.owner_email = account.email
    names = {"First name": body.first_name.strip()[:80], "Last name": body.last_name.strip()[:80]}
    for entry in session.scalars(select(AnswerEntry).where(AnswerEntry.label.in_(names))):
        entry.answer = names[entry.label] or entry.answer  # forms and emails read the name from the saved answers
    settings = session.get(AppSettings, 1)
    if settings is not None and names["First name"]:
        settings.owner_name = " ".join(filter(None, names.values()))[:80]
    session.commit()
    _sign_in(request, account)
    return Response(status_code=204)


@router.post("/api/setup/sign-in", status_code=204)
def sign_in(body: PinIn, request: Request) -> Response:
    account = _account(request)
    try:
        ok = account.verify(body.pin)
    except Locked as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from None
    if not ok:
        raise HTTPException(status_code=403, detail="Wrong PIN")
    _sign_in(request, account)
    return Response(status_code=204)


@router.put("/api/setup/pin", status_code=204, dependencies=[Depends(require_owner)])
def change_pin(body: PinChange, request: Request) -> Response:
    account = _account(request)
    try:
        account.change(body.current, body.new)
    except Locked as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from None
    except AccountError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    _sign_in(request, account)
    return Response(status_code=204)


def chrome_installed(platform: str = sys.platform) -> bool:
    if platform == "darwin":
        return any((base / "Applications" / "Google Chrome.app").is_dir() for base in (Path("/"), Path.home()))
    if platform.startswith("win"):
        return any((Path(os.environ[v]) / "Google" / "Chrome" / "Application" / "chrome.exe").is_file()
                   for v in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA") if os.environ.get(v))
    return shutil.which("google-chrome") is not None


@router.get("/api/setup/steps", dependencies=[Depends(require_owner)])
def steps(request: Request, session: Session = Depends(get_session)) -> dict:
    resume = request.app.state.settings.resume_path
    return {"pin": request.app.state.account is not None, "installed": request.app.state.quit is not None, "email": request.app.state.settings.owner_email,
            "chrome": chrome_installed(), "resume": bool(resume and resume.is_file()),
            "name": bool(get_owner_name(session)),
            "search": bool(session.scalar(select(func.count()).select_from(Profile))), "gmail": gmail_connected()}


@router.post("/api/setup/quit", status_code=202, dependencies=[Depends(require_owner)])
def quit_app(request: Request, background: BackgroundTasks, session: Session = Depends(get_session)) -> dict:
    """Close the installed app (it has no window of its own). Never in the middle of sending an application."""
    if request.app.state.quit is None:
        raise HTTPException(status_code=409, detail="This JobiFy runs as a service; it isn't closed from here")
    if session.scalar(select(func.count()).select_from(Application).where(Application.status.in_(("applying", "takeover")))):
        raise HTTPException(status_code=409, detail="An application is being sent. Try again when it is done.")
    background.add_task(request.app.state.quit)  # after the answer; the server then stops in order
    return {"closing": True}


@router.put("/api/setup/resume", status_code=204, dependencies=[Depends(require_owner)])
async def upload_resume(request: Request, session: Session = Depends(get_session)) -> Response:
    """The PDF exactly as it is. The first one is the original (version 1); a later one becomes a new version, the
    one JobiFy uses, and the earlier ones stay."""
    data = await read_resume(request)
    add_upload(session, request.app.state.settings, data, unquote(request.headers.get("x-file-name", "")))
    return Response(status_code=204)


import asyncio

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from jobapp.ai import LOCAL, PROVIDERS, AIClient, AIError, configured_client
from jobapp.apify import ACTORS, DEFAULT_CAP_USD, _month
from jobapp.auth import require_owner
from jobapp.host import MACHINE
from jobapp.config import delete_secret, has_secret, set_secret
from jobapp.db import get_session
from jobapp.gmail import GmailNotConnected, gmail_connected
from jobapp.gmail_imap import APP_PASSWORD_SECRET, ImapGmail
from jobapp.models import SOURCE_PORTALS, ApifyUsage, AppSettings, PortalState, WorkdayCompany
from jobapp.portals.base import SOURCE_LABELS
from jobapp.timeutil import now_utc

router = APIRouter(prefix="/api/connections", tags=["connections"], dependencies=[Depends(require_owner)])

MAX_TOKEN_LENGTH = 200
MAX_CAP_USD = 5.0
MAX_AI_KEY_LENGTH = 400
CONNECT_AI_HINT = "Connect an AI provider in Profile › Email & AI"


class TokenIn(BaseModel):
    # Length is checked in the handler: a validation error would echo the token back in its body.
    token: str


class CapIn(BaseModel):
    cap_usd: float = Field(ge=0, le=MAX_CAP_USD)


def _apify(session: Session) -> dict:
    month = _month(now_utc())
    used = dict(session.execute(select(ApifyUsage.source, func.sum(ApifyUsage.usd))
                                .where(ApifyUsage.month == month).group_by(ApifyUsage.source)).all())
    settings = session.get(AppSettings, 1)
    sources = []
    for portal in SOURCE_PORTALS:
        state = session.get(PortalState, portal)
        sources.append({
            "portal": portal,
            "label": SOURCE_LABELS[portal],
            "used_usd": round(used.get(portal) or 0.0, 6),
            "sub_budget_usd": ACTORS[portal].sub_budget_usd,
            "health": state.health if state else "ok",
            "last_error": state.last_error if state else "",
            "last_scan_at": state.last_scan_at if state else None,
            "next_scan_at": state.next_scan_at if state else None,
        })
    return {
        "connected": has_secret("apify_token"),
        "cap_usd": settings.apify_cap_usd if settings else DEFAULT_CAP_USD,
        "used_usd": round(sum(s["used_usd"] for s in sources), 6),
        "sources": sources,
    }


def _ai(session: Session) -> dict:
    settings = session.get(AppSettings, 1)
    provider = settings.ai_provider if settings else None
    online = bool(provider) and has_secret("ai_key")
    use_local = bool(settings and settings.ai_use_local)
    return {"provider": provider, "model": settings.ai_model if settings else None, "connected": online,
            "local": {"use": use_local, "model": settings.ai_local_model if settings else None}}


class AiIn(BaseModel):
    provider: str
    key: str | None = None  # length checked in the handler: a validation error would echo it back
    model: str | None = None


@router.get("")
def connections(request: Request, session: Session = Depends(get_session)) -> dict:
    tenants = sorted({t for t in session.scalars(select(WorkdayCompany.tenant))})
    app_settings = session.get(AppSettings, 1)
    connected = gmail_connected()
    return {
        "google": request.app.state.account is None,
        "gmail": {"connected": connected,
                  "can_send": connected and bool(app_settings and app_settings.gmail_can_send)},
        "workday_tenants": [{"tenant": t, "has_password": has_secret(f"workday_password:{t}")} for t in tenants],
        "apify": _apify(session),
        "ai": _ai(session),
    }


class AppPasswordIn(BaseModel):
    app_password: str  # checked in the handler: a validation error would echo it back


@router.put("/gmail", status_code=204)
async def put_gmail(body: AppPasswordIn, request: Request, session: Session = Depends(get_session)) -> Response:
    """Connect Gmail with an app password: tried once, then kept in the Keychain. PIN sign-in only."""
    if request.app.state.account is None:
        raise HTTPException(status_code=409, detail="Gmail is connected through Google here")
    password = "".join(body.app_password.split())
    if len(password) != 16 or not (password.isascii() and password.isalnum()):
        raise HTTPException(status_code=400, detail="An app password is 16 letters. Copy it from Google again.")
    client = request.app.state.imap_gmail(request.app.state.settings.owner_email, lambda: password)
    try:
        await client.check()
    except GmailNotConnected:
        raise HTTPException(status_code=400, detail="Gmail didn't accept that. Check that it is an app password "
                            "(not your normal one) made for the email address you gave JobiFy.") from None
    except httpx.HTTPError:
        raise HTTPException(status_code=503, detail="Couldn't reach Gmail. Check the internet; some work networks "
                            "block mail programs.") from None
    finally:
        await asyncio.to_thread(client.close)
    try:
        set_secret(APP_PASSWORD_SECRET, password)
    except RuntimeError:
        raise HTTPException(status_code=503, detail="Keychain unavailable") from None
    settings = session.get(AppSettings, 1)
    if settings is None:
        settings = AppSettings(id=1)
        session.add(settings)
    settings.gmail_can_send = True
    session.commit()
    return Response(status_code=204)


@router.delete("/gmail", status_code=204)
def delete_gmail(request: Request) -> Response:
    if request.app.state.account is None:
        raise HTTPException(status_code=409, detail="Gmail is connected through Google here")
    try:
        delete_secret(APP_PASSWORD_SECRET)
    except RuntimeError:
        raise HTTPException(status_code=503, detail="Keychain unavailable") from None
    return Response(status_code=204)


@router.put("/apify", status_code=204)
def put_apify_token(body: TokenIn, session: Session = Depends(get_session)) -> Response:
    token = body.token.strip()
    if not token or len(token) > MAX_TOKEN_LENGTH:
        raise HTTPException(status_code=422, detail=f"Token must be 1-{MAX_TOKEN_LENGTH} characters")
    try:
        set_secret("apify_token", token)
    except RuntimeError:
        raise HTTPException(status_code=503, detail="Keychain unavailable") from None
    for state in session.scalars(select(PortalState).where(PortalState.portal.in_(SOURCE_PORTALS),
                                                           PortalState.health == "needs_token")):
        state.health, state.last_error = "ok", ""
    session.commit()
    return Response(status_code=204)


@router.delete("/apify", status_code=204)
def delete_apify_token() -> Response:
    try:
        delete_secret("apify_token")
    except RuntimeError:
        raise HTTPException(status_code=503, detail="Keychain unavailable") from None
    return Response(status_code=204)


@router.put("/apify/cap", status_code=204)
def put_apify_cap(body: CapIn, session: Session = Depends(get_session)) -> Response:
    settings = session.get(AppSettings, 1)
    if settings is None:
        settings = AppSettings(id=1)
        session.add(settings)
    settings.apify_cap_usd = body.cap_usd
    session.commit()
    return Response(status_code=204)


@router.put("/ai", status_code=204)
def put_ai(body: AiIn, session: Session = Depends(get_session)) -> Response:
    if body.provider not in PROVIDERS:
        raise HTTPException(status_code=422, detail="Unknown AI provider")
    key = body.key.strip() if body.key is not None else None
    if key is not None and (not key or len(key) > MAX_AI_KEY_LENGTH):
        raise HTTPException(status_code=422, detail=f"Key must be 1-{MAX_AI_KEY_LENGTH} characters")
    settings = session.get(AppSettings, 1)
    if settings is None:
        settings = AppSettings(id=1)
        session.add(settings)
    if key is not None:
        if not key.isascii():
            raise HTTPException(status_code=400, detail="Key contains characters an API key can't have")
        try:
            set_secret("ai_key", key)
        except RuntimeError:
            raise HTTPException(status_code=503, detail="Keychain unavailable") from None
    elif settings.ai_provider != body.provider:
        # Never send one provider's key to another: drop it, so the UI asks for a key again.
        try:
            delete_secret("ai_key")
        except RuntimeError:
            raise HTTPException(status_code=503, detail="Keychain unavailable") from None
    if settings.ai_provider != body.provider:
        settings.ai_model = None  # a model name belongs to one provider
    settings.ai_provider = body.provider
    if body.model is not None:
        settings.ai_model = body.model.strip() or None
    session.commit()
    return Response(status_code=204)


@router.delete("/ai", status_code=204)
def delete_ai(session: Session = Depends(get_session)) -> Response:
    try:
        delete_secret("ai_key")
    except RuntimeError:
        raise HTTPException(status_code=503, detail="Keychain unavailable") from None
    settings = session.get(AppSettings, 1)
    if settings is not None:
        settings.ai_provider = settings.ai_model = None
        session.commit()
    return Response(status_code=204)


class LocalIn(BaseModel):
    use: bool
    model: str | None = None


@router.get("/ai/local/models")
async def local_models(request: Request) -> dict:
    """The writing models in this computer's Ollama (embedding models left out); 503 when Ollama isn't running."""
    try:
        names = await AIClient(LOCAL, "", None, getattr(request.app.state, "ai_http", None)).list_models()
    except AIError:
        raise HTTPException(status_code=503, detail=f"The local AI (Ollama) isn't running on this {MACHINE}") from None
    return {"models": [n for n in names if "embed" not in n.lower()]}


def _puller(request: Request):
    from jobapp.local_models import ModelPuller

    puller = getattr(request.app.state, "model_puller", None)
    if puller is None:
        puller = request.app.state.model_puller = ModelPuller(lambda: Session(request.app.state.engine))
    return puller


@router.get("/ai/local/setup")
async def local_setup(request: Request) -> dict:
    """Is Ollama running, which of JobiFy's two models it lacks, and how a download in progress is going."""
    return await _puller(request).setup()


@router.post("/ai/local/pull", status_code=202)
async def local_pull(request: Request) -> dict:
    """Have Ollama download the missing models (minutes; progress on GET /ai/local/setup)."""
    puller = _puller(request)
    s = await puller.setup()
    if not s["ollama"]:
        raise HTTPException(status_code=503, detail=f"The local AI (Ollama) isn't running on this {MACHINE}")
    puller.start(s["missing"])
    return await puller.setup()


@router.put("/ai/local", status_code=204)
def put_local(body: LocalIn, session: Session = Depends(get_session)) -> Response:
    """Switch between Local and the online provider. The online key and model stay saved either way."""
    settings = session.get(AppSettings, 1)
    if settings is None:
        settings = AppSettings(id=1)
        session.add(settings)
    settings.ai_use_local = body.use
    if body.model is not None:
        settings.ai_local_model = body.model.strip() or None
    session.commit()
    return Response(status_code=204)


def _client(request: Request, session: Session, provider: str | None = None) -> AIClient:
    client = configured_client(session, getattr(request.app.state, "ai_http", None), online=bool(provider))
    if client is None:
        raise HTTPException(status_code=409, detail=CONNECT_AI_HINT)
    if provider and provider != client.provider:
        raise HTTPException(status_code=422, detail="Save the key for this provider first")
    return client


@router.get("/ai/models")
async def ai_models(request: Request, provider: str | None = None, session: Session = Depends(get_session)) -> dict:
    client = _client(request, session, provider)
    try:
        return {"models": await client.list_models()}
    except AIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None


@router.post("/ai/test")
async def ai_test(request: Request, session: Session = Depends(get_session)) -> dict:
    client = _client(request, session)
    try:
        await client.complete("Reply with the single word OK.", "Say OK.")
    except AIError as exc:
        return {"ok": False, "message": str(exc)}
    return {"ok": True, "message": "Connected"}

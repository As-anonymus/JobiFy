from authlib.integrations.starlette_client import OAuth, OAuthError
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse, RedirectResponse, Response

from sqlalchemy import select
from starlette.requests import HTTPConnection
from sqlalchemy.orm import Session

from jobapp.config import Settings, get_secret, set_secret
from jobapp.db import get_session
from jobapp.models import AnswerEntry, AppSettings
from jobapp.gmail import GMAIL_SCOPE, GMAIL_SEND_SCOPE

GOOGLE_METADATA_URL = "https://accounts.google.com/.well-known/openid-configuration"

oauth = OAuth()
# Credentials are filled in by configure_oauth(); metadata is loaded lazily on authorize.
oauth.register(
    name="google",
    server_metadata_url=GOOGLE_METADATA_URL,
    client_kwargs={"scope": "openid email profile"},
)

# Separate client so normal sign-in never asks for Gmail access.
oauth.register(
    name="gmail",
    server_metadata_url=GOOGLE_METADATA_URL,
    client_kwargs={"scope": "openid email " + GMAIL_SCOPE + " " + GMAIL_SEND_SCOPE},
)

router = APIRouter()
api_router = APIRouter()


def configure_oauth(settings: Settings) -> None:
    oauth.google.client_id = settings.google_client_id
    oauth.google.client_secret = get_secret("google_client_secret")
    oauth.gmail.client_id = settings.google_client_id
    oauth.gmail.client_secret = oauth.google.client_secret


def require_owner(request: Request) -> str:
    email = signed_in(request)
    if not email:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return email


def signed_in(conn: HTTPConnection) -> str | None:
    """The signed-in owner of this request or socket. With a PIN, a session from before the last PIN change is out."""
    email = conn.session.get("user")
    account = getattr(conn.app.state, "account", None)
    if email and account is not None and conn.session.get("v") != (account.version or None):
        return None
    return email


LOCAL_HOSTS = ("127.0.0.1", "localhost")


def callback_base(request: Request) -> str:
    """Sign-in on the Mac itself comes back to 127.0.0.1; from the phone (Tailscale) to the public URL.

    Google only redirects to URIs registered in the OAuth client, so a forged Host header cannot
    send the code anywhere else.
    """
    settings: Settings = request.app.state.settings
    if request.url.hostname in LOCAL_HOSTS:
        return str(request.base_url).rstrip("/")
    return settings.public_base_url.rstrip("/")


@router.get("/auth/login")
async def login(request: Request):
    if request.app.state.account is not None:
        return RedirectResponse("/sign-in", status_code=302)
    if request.url.hostname == "localhost":  # the sign-in cookie must be set where Google comes back to
        return RedirectResponse(str(request.url.replace(hostname="127.0.0.1")))
    redirect_uri = f"{callback_base(request)}/auth/callback"
    return await oauth.google.authorize_redirect(request, redirect_uri)


@router.get("/auth/callback")
async def callback(request: Request):
    settings: Settings = request.app.state.settings
    try:
        token = await oauth.google.authorize_access_token(request)
    except OAuthError:  # e.g. the owner cancelled on Google, or a stale/mismatched state
        return PlainTextResponse("Sign-in did not complete. Go back to the app and try again.", status_code=400)
    info = token.get("userinfo") or {}
    email = (info.get("email") or "").strip()
    if not info.get("email_verified") or email.lower() != settings.owner_email.strip().lower():
        return PlainTextResponse("Not allowed", status_code=403)
    request.session["user"] = email
    return RedirectResponse("/", status_code=302)


@router.get("/auth/gmail/connect")
async def gmail_connect(request: Request, email: str = Depends(require_owner)):
    if request.app.state.account is not None:
        return RedirectResponse("/setup", status_code=302)  # Gmail through an app password
    redirect_uri = f"{callback_base(request)}/auth/gmail/callback"
    return await oauth.gmail.authorize_redirect(
        request, redirect_uri, access_type="offline", prompt="consent",
        include_granted_scopes="true", login_hint=email)


@router.get("/auth/gmail/callback")
async def gmail_callback(request: Request, _: str = Depends(require_owner),
                         session: Session = Depends(get_session)):
    settings: Settings = request.app.state.settings
    try:
        token = await oauth.gmail.authorize_access_token(request)
    except OAuthError:
        return PlainTextResponse("Gmail connection did not complete. Go back to the app and try again.", status_code=400)
    info = token.get("userinfo") or {}
    email = (info.get("email") or "").strip()
    if not info.get("email_verified") or email.lower() != settings.owner_email.strip().lower():
        return PlainTextResponse("Not allowed", status_code=403)
    granted = (token.get("scope") or "").split()
    if GMAIL_SCOPE not in granted:
        return PlainTextResponse("Gmail read access was not granted. Try again and tick the Gmail permission.",
                                 status_code=400)
    refresh = token.get("refresh_token")
    if not refresh:
        return PlainTextResponse("Google did not return a refresh token. Try connecting again.", status_code=400)
    set_secret("gmail_refresh_token", refresh)
    app_settings = session.get(AppSettings, 1)
    if app_settings is not None:
        app_settings.gmail_can_send = GMAIL_SEND_SCOPE in granted
        session.commit()
    return RedirectResponse("/more", status_code=302)


@router.post("/auth/logout")
async def logout(request: Request) -> Response:
    request.session.clear()
    return Response(status_code=204)


@api_router.get("/api/me")
def me(email: str = Depends(require_owner), session: Session = Depends(get_session)) -> dict[str, str]:
    """The owner's display name comes from the answer bank (First name + Last name), never the email."""
    rows = dict(session.execute(
        select(AnswerEntry.label, AnswerEntry.answer).where(AnswerEntry.label.in_(("First name", "Last name")))).all())
    name = " ".join(part for part in (rows.get("First name", "").strip(), rows.get("Last name", "").strip()) if part)
    return {"email": email, "name": name}

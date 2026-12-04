from authlib.integrations.starlette_client import OAuth, OAuthError
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse, RedirectResponse, Response

from jobapp.config import Settings, get_secret

GOOGLE_METADATA_URL = "https://accounts.google.com/.well-known/openid-configuration"

oauth = OAuth()
# Credentials are filled in by configure_oauth(); metadata is loaded lazily on authorize.
oauth.register(
    name="google",
    server_metadata_url=GOOGLE_METADATA_URL,
    client_kwargs={"scope": "openid email profile"},
)

router = APIRouter()
api_router = APIRouter()


def configure_oauth(settings: Settings) -> None:
    oauth.google.client_id = settings.google_client_id
    oauth.google.client_secret = get_secret("google_client_secret")


def require_owner(request: Request) -> str:
    email = request.session.get("user")
    if not email:
        raise HTTPException(status_code=401, detail="Not authenticated")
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


@router.post("/auth/logout")
async def logout(request: Request) -> Response:
    request.session.clear()
    return Response(status_code=204)


@api_router.get("/api/me")
def me(email: str = Depends(require_owner)) -> dict[str, str]:
    return {"email": email}

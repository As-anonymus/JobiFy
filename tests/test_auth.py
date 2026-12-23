import pytest


@pytest.fixture
def fake_google(monkeypatch):
    from jobapp import auth

    def set_user(email, verified):
        async def fake(request, **kwargs):
            return {"userinfo": {"email": email, "email_verified": verified}}

        monkeypatch.setattr(auth.oauth.google, "authorize_access_token", fake)

    return lambda email, verified: set_user(email, verified)


def test_owner_callback_sets_session(client, fake_google):
    fake_google(email="owner@example.com", verified=True)
    r = client.get("/auth/callback", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/"
    assert client.get("/api/me").json() == {"email": "owner@example.com", "name": ""}


def test_owner_email_case_insensitive(client, fake_google):
    fake_google(email="Owner@Example.com", verified=True)
    assert client.get("/auth/callback", follow_redirects=False).status_code == 302


def test_other_account_forbidden(client, fake_google):
    fake_google(email="someone@else.com", verified=True)
    r = client.get("/auth/callback", follow_redirects=False)
    assert r.status_code == 403
    assert client.get("/api/me").status_code == 401


def test_unverified_owner_forbidden(client, fake_google):
    fake_google(email="owner@example.com", verified=False)
    assert client.get("/auth/callback", follow_redirects=False).status_code == 403
    assert client.get("/api/me").status_code == 401


def test_api_requires_session(client):
    assert client.get("/api/me").status_code == 401


def test_logout_clears_session(client, fake_google):
    fake_google(email="owner@example.com", verified=True)
    client.get("/auth/callback", follow_redirects=False)
    assert client.post("/auth/logout").status_code == 204
    assert client.get("/api/me").status_code == 401


def test_login_redirects_to_google(client, monkeypatch):
    from starlette.responses import RedirectResponse
    from jobapp import auth

    seen = {}

    async def fake_redirect(request, redirect_uri, **kw):
        seen["uri"] = redirect_uri
        seen["scope"] = kw.get("scope")
        return RedirectResponse("https://accounts.google.com/x")

    monkeypatch.setattr(auth.oauth.google, "authorize_redirect", fake_redirect)
    r = client.get("/auth/login", follow_redirects=False)
    assert r.status_code in (302, 307)
    assert seen["uri"] == "http://127.0.0.1:8000/auth/callback"


def _capture_redirect(monkeypatch):
    from starlette.responses import RedirectResponse
    from jobapp import auth

    seen = {}

    async def fake_redirect(request, redirect_uri, **kw):
        seen["uri"] = redirect_uri
        return RedirectResponse("https://accounts.google.com/x")

    monkeypatch.setattr(auth.oauth.google, "authorize_redirect", fake_redirect)
    return seen


def test_login_on_the_mac_uses_local_callback(client, monkeypatch):
    seen = _capture_redirect(monkeypatch)
    client.app.state.settings.public_base_url = "https://jobapp-mac.example.ts.net"
    client.get("http://127.0.0.1:8000/auth/login", follow_redirects=False)
    assert seen["uri"] == "http://127.0.0.1:8000/auth/callback"


def test_login_from_the_phone_uses_public_callback(client, monkeypatch):
    seen = _capture_redirect(monkeypatch)
    client.app.state.settings.public_base_url = "https://jobapp-mac.example.ts.net"
    client.get("https://jobapp-mac.example.ts.net/auth/login", follow_redirects=False)
    assert seen["uri"] == "https://jobapp-mac.example.ts.net/auth/callback"


def test_owner_client_fixture(owner_client):
    assert owner_client.get("/api/me").json() == {"email": "owner@example.com", "name": ""}


def test_cancelled_google_sign_in_is_a_clear_400(client, monkeypatch):
    from authlib.integrations.starlette_client import OAuthError

    from jobapp import auth

    async def cancelled(request, **kwargs):
        raise OAuthError(error="access_denied", description="user cancelled")

    monkeypatch.setattr(auth.oauth.google, "authorize_access_token", cancelled)
    r = client.get("/auth/callback?error=access_denied", follow_redirects=False)
    assert r.status_code == 400
    assert "Sign-in did not complete" in r.text
    assert client.get("/api/me").status_code == 401


def test_every_api_route_requires_owner(client):
    """Routers added later must stay owner-only; only /api/health and the installed app's sign-in are public."""
    import re

    from fastapi.routing import iter_route_contexts

    checked = []
    for route in iter_route_contexts(client.app.routes):
        if not route.path.startswith("/api/") or route.path == "/api/health":
            continue
        if route.methods is None:  # a WebSocket: it checks the session itself (tests/api/test_takeover_api.py)
            continue
        path = re.sub(r"\{[^}]+\}", "1", route.path)
        for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
            if (method, path) in {("GET", "/api/setup"), ("POST", "/api/setup"), ("POST", "/api/setup/sign-in")}:
                continue  # before sign-in by design (tests/api/test_setup.py)
            r = client.request(method, path, json={})
            assert r.status_code == 401, f"{method} {route.path} -> {r.status_code}"
            checked.append((method, route.path))
    assert ("GET", "/api/me") in checked and ("POST", "/api/portals/{portal}/scan") in checked
    assert len(checked) >= 20


def test_me_name_comes_from_the_answer_bank(client, fake_google, session):
    from sqlalchemy import select

    from jobapp.models import AnswerEntry

    fake_google(email="owner@example.com", verified=True)
    client.get("/auth/callback", follow_redirects=False)
    for label, answer in (("First name", " Jane "), ("Last name", "Doe")):
        entry = session.scalars(select(AnswerEntry).where(AnswerEntry.label == label)).one()
        entry.answer = answer
    session.commit()
    assert client.get("/api/me").json()["name"] == "Jane Doe"


def test_sign_in_from_localhost_moves_to_the_address_google_returns_to(settings, engine):
    """The sign-in cookie set on localhost isn't sent to 127.0.0.1, where Google comes back."""
    from fastapi.testclient import TestClient
    from jobapp.main import create_app

    with TestClient(create_app(settings, engine=engine), base_url="http://localhost:8000") as c:
        r = c.get("/auth/login", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == "http://127.0.0.1:8000/auth/login"

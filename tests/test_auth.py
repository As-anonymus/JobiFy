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
    assert client.get("/api/me").json() == {"email": "owner@example.com"}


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


def test_owner_client_fixture(owner_client):
    assert owner_client.get("/api/me").json() == {"email": "owner@example.com"}

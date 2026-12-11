from sqlalchemy import select

from jobapp import auth
from jobapp.gmail import GMAIL_SCOPE, GMAIL_SEND_SCOPE
from jobapp.models import AppSettings


def _connect(owner_client, monkeypatch, scope, fake_keyring):
    async def fake(request):
        return {"userinfo": {"email": "owner@example.com", "email_verified": True},
                "scope": scope, "refresh_token": "rt"}

    monkeypatch.setattr(auth.oauth.gmail, "authorize_access_token", fake)
    return owner_client.get("/auth/gmail/callback", follow_redirects=False)


def test_gmail_client_requests_both_scopes():
    scope = auth.oauth.gmail.client_kwargs["scope"].split()
    assert GMAIL_SCOPE in scope and GMAIL_SEND_SCOPE in scope


def test_callback_sets_can_send_from_granted_scope(owner_client, monkeypatch, fake_keyring, session):
    r = _connect(owner_client, monkeypatch, f"openid email {GMAIL_SCOPE} {GMAIL_SEND_SCOPE}", fake_keyring)
    assert r.status_code == 302
    session.expire_all()
    assert session.get(AppSettings, 1).gmail_can_send is True
    _connect(owner_client, monkeypatch, f"openid email {GMAIL_SCOPE}", fake_keyring)
    session.expire_all()
    assert session.get(AppSettings, 1).gmail_can_send is False  # read-only grant: still connected


def test_callback_still_requires_readonly(owner_client, monkeypatch, fake_keyring):
    r = _connect(owner_client, monkeypatch, f"openid email {GMAIL_SEND_SCOPE}", fake_keyring)
    assert r.status_code == 400

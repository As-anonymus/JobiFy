import base64
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from jobapp import gmail
from jobapp.gmail import GmailClient, GmailNotConnected, extract_workday_links, find_verification_link


def b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def make_client(handler, refresh=lambda: "rt"):
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return GmailClient("cid", lambda: "csecret", refresh, http)


async def test_refreshes_access_token_once_and_caches():
    calls = {"token": 0, "api": 0}

    def handler(req):
        if req.url.host == "oauth2.googleapis.com":
            calls["token"] += 1
            body = req.content.decode()
            assert "grant_type=refresh_token" in body and "refresh_token=rt" in body
            return httpx.Response(200, json={"access_token": "at", "expires_in": 3600})
        calls["api"] += 1
        assert req.headers["authorization"] == "Bearer at"
        return httpx.Response(200, json={"messages": [{"id": "m1"}]})

    c = make_client(handler)
    assert await c.search("x") == ["m1"]
    assert await c.search("y") == ["m1"]
    assert calls == {"token": 1, "api": 2}


async def test_search_and_get_text_decodes_base64url_parts():
    def handler(req):
        if req.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "at", "expires_in": 3600})
        if req.url.path.endswith("/messages"):
            assert req.url.params["q"] == "from:x" and req.url.params["maxResults"] == "5"
            return httpx.Response(200, json={"messages": [{"id": "m1"}, {"id": "m2"}]})
        assert req.url.params["format"] == "full"
        return httpx.Response(200, json={"payload": {
            "headers": [{"name": "From", "value": "Workday <noreply@myworkday.com>"},
                        {"name": "Subject", "value": "Verify"}],
            "mimeType": "multipart/alternative",
            "parts": [
                {"mimeType": "text/plain", "body": {"data": b64("plain ünï text")}},
                {"mimeType": "multipart/related", "parts": [
                    {"mimeType": "text/html", "body": {"data": b64("<a href='https://a.myworkday.com/v'>x</a>")}}]},
                {"mimeType": "image/png", "body": {"data": b64("IGNORED")}},
            ]}, "internalDate": "1000"})

    c = make_client(handler)
    assert await c.search("from:x", 5) == ["m1", "m2"]
    frm, subject, body = await c.get_text("m1")
    assert frm == "Workday <noreply@myworkday.com>" and subject == "Verify"
    assert "plain ünï text" in body and "https://a.myworkday.com/v" in body and "IGNORED" not in body


async def test_search_empty_result():
    def handler(req):
        if req.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "at", "expires_in": 3600})
        return httpx.Response(200, json={"resultSizeEstimate": 0})

    assert await make_client(handler).search("x") == []


async def test_invalid_grant_deletes_token_and_raises(fake_keyring):
    from jobapp.config import KEYRING_SERVICE, delete_secret, get_secret, set_secret

    set_secret("gmail_refresh_token", "rt")

    def handler(req):
        return httpx.Response(400, json={"error": "invalid_grant"})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    c = GmailClient("cid", lambda: "s", lambda: get_secret("gmail_refresh_token"), http,
                    on_invalid_grant=lambda: delete_secret("gmail_refresh_token"))
    with pytest.raises(GmailNotConnected):
        await c.search("x")
    assert (KEYRING_SERVICE, "gmail_refresh_token") not in fake_keyring


async def test_no_refresh_token_raises_not_connected(fake_keyring, monkeypatch):
    from jobapp.config import get_secret

    monkeypatch.delenv("JOBAPP_GMAIL_REFRESH_TOKEN", raising=False)
    c = make_client(lambda req: httpx.Response(500), refresh=lambda: get_secret("gmail_refresh_token"))
    with pytest.raises(GmailNotConnected):
        await c.search("x")


def test_extract_workday_links_filters_hosts():
    body = ("a https://acme.wd5.myworkdayjobs.com/en-US/x/verify?t=1 b http://acme.myworkday.com/insecure "
            "c https://evil.example.com/verify d https://tenant.myworkday.com/a/b. "
            "e https://acme.wd5.myworkdayjobs.com/en-US/x/verify?t=1 f https://evilmyworkday.com/x "
            "g <a href=\"https://exact.host.com/ok\">y</a>")
    assert extract_workday_links(body, "exact.host.com") == [
        "https://acme.wd5.myworkdayjobs.com/en-US/x/verify?t=1",
        "https://tenant.myworkday.com/a/b",
        "https://exact.host.com/ok",
    ]


class FakeGmail:
    def __init__(self, messages, search_results=None):
        self.messages = messages  # id -> (internal_date_ms, body)
        self.searches = []

    async def search(self, q, max_results=10):
        self.searches.append(q)
        return list(self.messages)

    async def get_text(self, msg_id):
        return ("noreply@myworkday.com", "Verify", self.messages[msg_id][1])

    async def internal_date(self, msg_id):
        return datetime.fromtimestamp(self.messages[msg_id][0] / 1000, tz=timezone.utc)


async def test_find_verification_link_ignores_older_messages():
    since = datetime(2026, 1, 1, tzinfo=timezone.utc)
    ms = lambda dt: int(dt.timestamp() * 1000)
    fake = FakeGmail({
        "old": (ms(since - timedelta(hours=1)), "https://a.myworkday.com/verify?old=1"),
        "new": (ms(since + timedelta(minutes=1)),
                "https://a.myworkday.com/unsubscribe https://a.myworkday.com/Activate?new=1"),
    })

    async def nosleep(_):
        raise AssertionError("should not sleep")

    link = await find_verification_link(fake, "a.myworkday.com", since, sleep=nosleep)
    assert link == "https://a.myworkday.com/Activate?new=1"
    assert fake.searches == ["from:(myworkday.com OR myworkdayjobs.com OR workday.com) newer_than:1d"]


async def test_find_verification_link_times_out_returns_none():
    fake = FakeGmail({})
    slept = []

    async def fake_sleep(s):
        slept.append(s)

    r = await find_verification_link(fake, "a.myworkday.com", datetime.now(timezone.utc),
                                     timeout_s=30, poll_s=10, sleep=fake_sleep)
    assert r is None and slept == [10, 10, 10]


@pytest.fixture
def gmail_google(monkeypatch):
    from jobapp import auth

    def set_token(email, verified, refresh="new-rt"):
        async def fake(request, **kwargs):
            return {"userinfo": {"email": email, "email_verified": verified}, "refresh_token": refresh}

        monkeypatch.setattr(auth.oauth.gmail, "authorize_access_token", fake)

    return set_token


def test_gmail_callback_wrong_account_403_stores_nothing(client, gmail_google, fake_keyring):
    gmail_google("someone@else.com", True)
    r = client.get("/auth/gmail/callback", follow_redirects=False)
    assert r.status_code in (401, 403)
    assert fake_keyring == {}


def test_gmail_callback_stores_token_for_owner(owner_client, gmail_google, fake_keyring):
    gmail_google("owner@example.com", True)
    r = owner_client.get("/auth/gmail/callback", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/more"
    assert fake_keyring[("jobapp", "gmail_refresh_token")] == "new-rt"


def test_gmail_callback_wrong_account_with_owner_session_403(owner_client, gmail_google, fake_keyring):
    gmail_google("someone@else.com", True)
    assert owner_client.get("/auth/gmail/callback", follow_redirects=False).status_code == 403
    assert fake_keyring == {}


def test_gmail_connect_requests_offline_readonly(owner_client, monkeypatch):
    from starlette.responses import RedirectResponse
    from jobapp import auth

    seen = {}

    async def fake_redirect(request, redirect_uri, **kw):
        seen.update(uri=redirect_uri, **kw)
        return RedirectResponse("https://accounts.google.com/x")

    monkeypatch.setattr(auth.oauth.gmail, "authorize_redirect", fake_redirect)
    r = owner_client.get("/auth/gmail/connect", follow_redirects=False)
    assert r.status_code in (302, 307)
    assert seen["uri"] == "http://testserver/auth/gmail/callback" or seen["uri"].endswith("/auth/gmail/callback")
    assert seen["access_type"] == "offline" and seen["prompt"] == "consent"
    assert seen["include_granted_scopes"] == "true" and seen["login_hint"] == "owner@example.com"


def test_gmail_connect_requires_owner(client):
    assert client.get("/auth/gmail/connect", follow_redirects=False).status_code == 401

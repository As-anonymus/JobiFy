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


async def test_invalid_grant_deletes_token_by_default(fake_keyring, settings, owner_client):
    from jobapp.config import KEYRING_SERVICE
    from jobapp.gmail import build_gmail_client

    fake_keyring[(KEYRING_SERVICE, "gmail_refresh_token")] = "rt"

    def handler(req):
        return httpx.Response(400, json={"error": "invalid_grant"})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    c = build_gmail_client(settings, http)
    with pytest.raises(GmailNotConnected):
        await c.search("x")
    assert (KEYRING_SERVICE, "gmail_refresh_token") not in fake_keyring
    assert owner_client.get("/api/connections").json()["gmail"] == {"connected": False, "can_send": False}


async def test_build_gmail_client_without_token_raises(fake_keyring, settings):
    from jobapp.gmail import build_gmail_client

    with pytest.raises(GmailNotConnected):
        build_gmail_client(settings, httpx.AsyncClient())


async def test_401_refreshes_once_and_retries_then_not_connected():
    calls = {"token": 0, "api": 0}

    def handler(req):
        if req.url.host == "oauth2.googleapis.com":
            calls["token"] += 1
            return httpx.Response(200, json={"access_token": f"at{calls['token']}", "expires_in": 3600})
        calls["api"] += 1
        if req.headers["authorization"] == "Bearer at1":
            return httpx.Response(401, json={})
        return httpx.Response(200, json={"messages": [{"id": "m"}]})

    assert await make_client(handler).search("x") == ["m"]
    assert calls == {"token": 2, "api": 2}

    always = make_client(lambda req: httpx.Response(200, json={"access_token": "a", "expires_in": 3600})
                         if req.url.host == "oauth2.googleapis.com" else httpx.Response(401, json={}))
    with pytest.raises(GmailNotConnected):
        await always.search("x")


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
    def __init__(self, messages, sender="Workday <noreply@myworkday.com>"):
        self.messages = messages  # id -> (internal_date_ms, body)
        self.sender = sender
        self.searches = []

    async def search(self, q, max_results=10):
        self.searches.append(q)
        return list(self.messages)

    async def get_text(self, msg_id):
        return (self.sender, "Verify", self.messages[msg_id][1])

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
    assert fake.searches == [gmail.VERIFY_QUERY] and "newer_than:7d" in gmail.VERIFY_QUERY


async def test_find_verification_link_times_out_returns_none():
    fake = FakeGmail({})
    slept = []

    async def fake_sleep(s):
        slept.append(s)

    r = await find_verification_link(fake, "a.myworkday.com", datetime.now(timezone.utc),
                                     timeout_s=30, poll_s=10, sleep=fake_sleep)
    assert r is None and slept == [10, 10, 10]


async def test_find_verification_link_ignores_spoofed_sender():
    since = datetime(2026, 1, 1, tzinfo=timezone.utc)
    body = "https://a.myworkday.com/verify?x=1"
    msgs = {"m": (int((since + timedelta(minutes=1)).timestamp() * 1000), body)}

    async def nosleep(_):
        pass

    for sender in ("noreply@myworkday.com.evil.io", "Workday <noreply@myworkday.com> <x@evil.io>",
                   "\"noreply@myworkday.com\" <phish@evil.io>", "phish@evilmyworkday.com"):
        assert await find_verification_link(FakeGmail(msgs, sender), "a.myworkday.com", since,
                                            timeout_s=0, sleep=nosleep) is None, sender
    for sender in ("Workday <no-reply@us.workday.com>", "x@acme.wd5.myworkdayjobs.com"):
        assert await find_verification_link(FakeGmail(msgs, sender), "a.myworkday.com", since,
                                            timeout_s=0, sleep=nosleep) == body


@pytest.fixture
def gmail_google(monkeypatch):
    from jobapp import auth

    def set_token(email, verified, refresh="new-rt", scope="openid email " + gmail.GMAIL_SCOPE):
        async def fake(request, **kwargs):
            return {"userinfo": {"email": email, "email_verified": verified}, "refresh_token": refresh, "scope": scope}

        monkeypatch.setattr(auth.oauth.gmail, "authorize_access_token", fake)

    return set_token


def test_gmail_callback_requires_owner_session(client, gmail_google, fake_keyring):
    gmail_google("owner@example.com", True)
    assert client.get("/auth/gmail/callback", follow_redirects=False).status_code == 401
    assert fake_keyring == {}


def test_gmail_callback_without_gmail_scope_400_stores_nothing(owner_client, gmail_google, fake_keyring):
    gmail_google("owner@example.com", True, scope="openid email")
    r = owner_client.get("/auth/gmail/callback", follow_redirects=False)
    assert r.status_code == 400 and "Gmail read access was not granted" in r.text
    assert fake_keyring == {}


def test_oauth_client_scopes():
    from jobapp import auth

    assert auth.oauth.gmail.client_kwargs["scope"] == "openid email " + gmail.GMAIL_SCOPE + " " + gmail.GMAIL_SEND_SCOPE
    assert auth.oauth.google.client_kwargs["scope"] == "openid email profile"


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
    assert seen["uri"] == "http://127.0.0.1:8000/auth/gmail/callback"
    assert seen["access_type"] == "offline" and seen["prompt"] == "consent"
    assert seen["include_granted_scopes"] == "true" and seen["login_hint"] == "owner@example.com"


def test_gmail_connect_requires_owner(client):
    assert client.get("/auth/gmail/connect", follow_redirects=False).status_code == 401


async def test_find_verification_link_ignores_other_tenants():
    since = datetime(2026, 1, 1, tzinfo=timezone.utc)
    at = int((since + timedelta(minutes=1)).timestamp() * 1000)

    async def nosleep(_):
        pass

    other = {"m": (at, "https://other.wd3.myworkdayjobs.com/en-US/x/verify?t=1 "
                       "https://wd3.myworkday.com/other/activate?t=2")}
    assert await find_verification_link(FakeGmail(other), "expedia.wd108.myworkdayjobs.com", since,
                                        timeout_s=0, sleep=nosleep) is None
    ours = {"m": (at, "https://other.wd3.myworkdayjobs.com/en-US/x/verify?t=1 "
                      "https://expedia.wd108.myworkdayjobs.com/en-US/search/activate?t=3")}
    assert await find_verification_link(FakeGmail(ours), "expedia.wd108.myworkdayjobs.com", since,
                                        timeout_s=0, sleep=nosleep) == \
        "https://expedia.wd108.myworkdayjobs.com/en-US/search/activate?t=3"
    tenant_path = {"m": (at, "https://wd108.myworkday.com/expedia/activate?t=4")}
    assert await find_verification_link(FakeGmail(tenant_path), "expedia.wd108.myworkdayjobs.com", since,
                                        timeout_s=0, sleep=nosleep) == "https://wd108.myworkday.com/expedia/activate?t=4"


async def test_company_domain_mail_counts_only_for_its_exact_careers_host():
    """TVH sends "Verify your candidate account" from tvh.com, not from Workday."""
    since = datetime(2026, 1, 1, tzinfo=timezone.utc)
    host = "tvh.wd3.myworkdayjobs.com"
    at = int((since + timedelta(minutes=1)).timestamp() * 1000)
    good = f"https://{host}/en-US/JobsatTVH/activate/abc?redirect=x"

    async def nosleep(_):
        pass

    async def find(sender, body, h=host):
        return await find_verification_link(FakeGmail({"m": (at, body)}, sender), h, since, timeout_s=0, sleep=nosleep)

    assert await find("TVH <no-reply@tvh.com>", good) == good
    assert await find("x@mail.tvh.com", good) == good
    for sender in ("phish@tvh.evil.io", "phish@evil.io", "x@nottvh.com"):
        assert await find(sender, good) is None, sender
    # the company's mail never vouches for a myworkday.com link, only its own careers host
    assert await find("x@tvh.com", "https://wd3.myworkday.com/tvh/activate/abc") is None
    # nor for another company's careers host
    assert await find("x@tvh.com", "https://hp.wd5.myworkdayjobs.com/x/activate/1", "hp.wd5.myworkdayjobs.com") is None


GH_SENDER = "Greenhouse <no-reply@us.greenhouse-mail.io>"
GH_BODY = ("Hi, Copy and paste this code into the security code field on your application to Globex: "
           "Xq7Lm2Pa  If you did not apply, ignore this email.")


class FakeGhMail(FakeGmail):
    def __init__(self, messages):
        super().__init__({k: (v[0], v[2]) for k, v in messages.items()})
        self.senders = {k: v[1] for k, v in messages.items()}

    async def get_text(self, msg_id):
        return (self.senders[msg_id], "Security code for your application to Globex", self.messages[msg_id][1])


async def test_find_greenhouse_code_reads_the_code_after_submit():
    from jobapp.gmail import find_greenhouse_code

    since = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)
    ms = int(since.timestamp() * 1000)
    client = FakeGhMail({"old": (ms - 60_000, GH_SENDER, GH_BODY.replace("Xq7Lm2Pa", "OLDCODE1")),
                         "new": (ms + 5_000, GH_SENDER, GH_BODY)})
    assert await find_greenhouse_code(client, "Globex", since, timeout_s=0) == "Xq7Lm2Pa"
    assert "greenhouse" in client.searches[0]


async def test_find_greenhouse_code_ignores_other_senders_and_companies():
    from jobapp.gmail import find_greenhouse_code

    since = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)
    ms = int(since.timestamp() * 1000) + 5_000
    spoof = FakeGhMail({"a": (ms, "Greenhouse <no-reply@greenhouse-mail.io.evil.com>", GH_BODY)})
    assert await find_greenhouse_code(spoof, "Globex", since, timeout_s=0) is None
    other = FakeGhMail({"a": (ms, GH_SENDER, GH_BODY.replace("Globex", "Initech"))})
    other.get_text = lambda mid: _subject(other, mid, "Security code for your application to Initech")
    assert await find_greenhouse_code(other, "Globex", since, timeout_s=0) is None


async def _subject(client, msg_id, subject):
    return (client.senders[msg_id], subject, client.messages[msg_id][1])


async def test_find_greenhouse_code_accepts_any_of_the_company_names():
    from jobapp.gmail import find_greenhouse_code

    since = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)
    client = FakeGhMail({"a": (int(since.timestamp() * 1000) + 5_000, GH_SENDER, GH_BODY)})
    assert await find_greenhouse_code(client, ("Globex India Pvt Ltd", "Globex"), since, timeout_s=0) == "Xq7Lm2Pa"


async def test_find_greenhouse_code_takes_a_mail_stamped_just_before_the_click():
    # Live NiCE, 2026-12-14: the mail's time is whole seconds (13:12:42.000); Submit was clicked at 13:12:42.4.
    from jobapp.gmail import find_greenhouse_code

    since = datetime(2026, 12, 13, 10, 0, 0, 400_000, tzinfo=timezone.utc)
    ms = int(since.timestamp() * 1000)
    client = FakeGhMail({"now": (ms - 400, GH_SENDER, GH_BODY)})
    assert await find_greenhouse_code(client, "Globex", since, timeout_s=0) == "Xq7Lm2Pa"


async def test_find_greenhouse_code_prefers_the_newest_mail():
    from jobapp.gmail import find_greenhouse_code

    since = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)
    ms = int(since.timestamp() * 1000)
    client = FakeGhMail({"earlier": (ms - 10_000, GH_SENDER, GH_BODY.replace("Xq7Lm2Pa", "EARLIER1")),
                         "latest": (ms + 3_000, GH_SENDER, GH_BODY)})
    assert await find_greenhouse_code(client, "Globex", since, timeout_s=0) == "Xq7Lm2Pa"

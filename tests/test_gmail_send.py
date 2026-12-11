import base64
import json
from datetime import timezone

import httpx
import pytest

from jobapp.gmail import GMAIL_SEND_SCOPE, GmailClient, GmailSendForbidden


def make_client(handler):
    return GmailClient("cid", lambda: "cs", lambda: "rt", httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def token_or(handler):
    def wrapped(req):
        if req.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "at", "expires_in": 3600})
        return handler(req)

    return wrapped


async def test_send_posts_base64url_raw_and_thread_id():
    seen = {}

    def handler(req):
        seen["path"], seen["body"], seen["auth"] = req.url.path, json.loads(req.content), req.headers["authorization"]
        return httpx.Response(200, json={"id": "m1", "threadId": "t9"})

    raw = b"Subject: \xe2\x80\x94 hi\r\n\r\nbody??>>"
    assert await make_client(token_or(handler)).send(raw, "t9") == ("m1", "t9")
    assert seen["path"].endswith("/messages/send") and seen["auth"] == "Bearer at"
    assert seen["body"]["threadId"] == "t9"
    assert base64.urlsafe_b64decode(seen["body"]["raw"]) == raw


async def test_send_without_thread_omits_thread_id_and_403_raises():
    bodies = []

    def ok(req):
        bodies.append(json.loads(req.content))
        return httpx.Response(200, json={"id": "m1", "threadId": "t1"})

    assert await make_client(token_or(ok)).send(b"x", None) == ("m1", "t1")
    assert "threadId" not in bodies[0]
    forbidden = make_client(token_or(lambda req: httpx.Response(403, json={"error": {"message": "scope"}})))
    with pytest.raises(GmailSendForbidden):
        await forbidden.send(b"x", None)


async def test_thread_returns_from_snippet_date_and_message_id():
    def handler(req):
        assert req.url.path.endswith("/threads/t1") and req.url.params["format"] == "metadata"
        assert req.url.params.get_list("metadataHeaders") == ["From", "Message-ID"]
        return httpx.Response(200, json={"messages": [
            {"snippet": "a &amp; b", "internalDate": "1000000", "payload": {"headers": [
                {"name": "From", "value": "R <r@x.test>"}, {"name": "Message-ID", "value": "<m@x>"}]}}]})

    [m] = await make_client(token_or(handler)).thread("t1")
    assert m["from"] == "R <r@x.test>" and m["snippet"] == "a & b" and m["message_id"] == "<m@x>"
    assert m["internal_date"].tzinfo is timezone.utc and m["internal_date"].timestamp() == 1000


async def test_profile_email_is_cached():
    calls = []

    def handler(req):
        calls.append(req.url.path)
        return httpx.Response(200, json={"emailAddress": "me@example.com"})

    c = make_client(token_or(handler))
    assert await c.profile_email() == "me@example.com" and await c.profile_email() == "me@example.com"
    assert len(calls) == 1


def test_send_scope():
    assert GMAIL_SEND_SCOPE.endswith("/gmail.send")

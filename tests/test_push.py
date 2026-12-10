import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import Session

from jobapp import push
from jobapp.models import PushSubscription

DAY = datetime(2026, 12, 11, 6, 0, tzinfo=timezone.utc)  # 11:30 IST, active
NIGHT = datetime(2026, 12, 10, 20, 0, tzinfo=timezone.utc)  # 01:30 IST, quiet


@pytest.fixture
def sent(_push_isolation):
    return _push_isolation


@pytest.fixture
def subs(engine, fake_keyring):
    push.configure(lambda: Session(engine))

    def add(*endpoints):
        with Session(engine) as s:
            for e in endpoints:
                s.add(PushSubscription(endpoint=e, p256dh="p", auth="a"))
            s.commit()

    def endpoints():
        with Session(engine) as s:
            return sorted(x.endpoint for x in s.query(PushSubscription))

    add.endpoints = endpoints
    return add


def _go(*args, **kw):
    fut = push.notify(*args, **kw)
    return fut.result(timeout=5) if fut else None


def test_grouping_one_push_then_summary(subs, sent):
    subs("https://push.example/1")
    _go("needs_answer", "Needs your answer", "Acme - DS", "/review?seg=needs", now=DAY)
    assert _go("needs_answer", "Needs your answer", "B - DS", "/review?seg=needs", now=DAY + timedelta(minutes=3)) is None
    assert len(sent) == 1
    _go("needs_answer", "Needs your answer", "C - DS", "/review?seg=needs", now=DAY + timedelta(minutes=11))
    assert len(sent) == 2
    assert json.loads(sent[1][1]) == {"title": "Jobs need answers", "body": "2 jobs need answers",
                                      "url": "/review?seg=needs"}


def test_kinds_group_independently(subs, sent):
    subs("https://push.example/1")
    _go("needs_answer", "t", "b", "/", now=DAY)
    _go("applied", "t", "b", "/tracker", now=DAY)
    assert len(sent) == 2


def test_quiet_hours_send_nothing_and_do_not_count(subs, sent):
    subs("https://push.example/1")
    assert _go("applied", "t", "b", "/", now=NIGHT) is None
    assert sent == []
    _go("applied", "t", "b", "/", now=DAY)  # dropped events left no group behind
    assert len(sent) == 1


def test_410_deletes_subscription_and_404_too(subs, sent, monkeypatch):
    subs("https://push.example/gone", "https://push.example/missing", "https://push.example/ok")

    def sender(sub, payload, vapid):
        status = {"gone": 410, "missing": 404}.get(sub["endpoint"].rsplit("/", 1)[1])
        if status:
            raise push.PushError(status)
        sent.append((sub, payload))

    monkeypatch.setattr(push, "_sender", sender)
    assert _go("applied", "t", "b", "/", now=DAY) == 1
    assert subs.endpoints() == ["https://push.example/ok"]


def test_failing_subscription_does_not_stop_others_and_is_kept(subs, sent, monkeypatch):
    subs("https://push.example/a", "https://push.example/b", "https://push.example/c")

    def sender(sub, payload, vapid):
        if sub["endpoint"].endswith("/a"):
            raise push.PushError(500)
        if sub["endpoint"].endswith("/b"):
            raise RuntimeError("boom")
        sent.append((sub, payload))

    monkeypatch.setattr(push, "_sender", sender)
    assert _go("applied", "t", "b", "/", now=DAY) == 1
    assert len(subs.endpoints()) == 3


def test_payload_shape_and_no_personal_data(subs, sent):
    subs("https://push.example/1")
    _go("applied", "T" * 500, "B" * 500, "https://evil.example/x?token=1", now=DAY)
    sub, payload = sent[0]
    data = json.loads(payload)
    assert set(data) == {"title", "body", "url"}
    assert len(data["title"]) <= 80 and len(data["body"]) <= 140
    assert data["url"] == "/"  # only same-origin paths survive
    assert "p256dh" not in payload and "https://push.example" not in payload


def test_notify_never_raises(monkeypatch):
    monkeypatch.setattr(push, "_decide", lambda *a: 1 / 0)
    assert push.notify("applied", "t", "b", now=DAY) is None


def test_vapid_key_generated_once_and_kept_in_keychain(fake_keyring):
    k1 = push.public_key()
    assert push.public_key() == k1
    assert len(k1) == 87 and "=" not in k1  # uncompressed P-256 point, base64url
    assert [n for (_, n) in fake_keyring] == ["webpush_vapid_private"]


def test_send_failure_is_not_logged_with_endpoint(subs, sent, monkeypatch, caplog):
    subs("https://push.example/secret-endpoint")
    monkeypatch.setattr(push, "_sender", lambda *a: (_ for _ in ()).throw(push.PushError(500)))
    _go("applied", "t", "b", "/", now=DAY)
    assert "secret-endpoint" not in caplog.text


def test_api_key_subscribe_status_test_unsubscribe(owner_client, fake_keyring, sent):
    key = owner_client.get("/api/push/key").json()["key"]
    assert len(key) == 87
    body = {"endpoint": "https://push.example/1", "keys": {"p256dh": "p", "auth": "a"}}
    assert owner_client.post("/api/push/subscribe", json=body).status_code == 204
    assert owner_client.post("/api/push/subscribe", json=body).status_code == 204  # idempotent
    assert owner_client.get("/api/push/status", params={"endpoint": body["endpoint"]}).json() == {"subscribed": True}
    assert owner_client.post("/api/push/test").json() == {"sent": 1}
    assert json.loads(sent[0][1])["title"] == "Test notification"
    assert owner_client.request("DELETE", "/api/push/subscribe", json={"endpoint": body["endpoint"]}).status_code == 204
    assert owner_client.get("/api/push/status", params={"endpoint": body["endpoint"]}).json() == {"subscribed": False}
    assert owner_client.post("/api/push/test").json() == {"sent": 0}


def test_api_rejects_non_https_endpoint(owner_client):
    r = owner_client.post("/api/push/subscribe", json={"endpoint": "http://x", "keys": {"p256dh": "p", "auth": "a"}})
    assert r.status_code == 422


def test_test_push_ignores_quiet_hours(owner_client, fake_keyring, sent, monkeypatch):
    monkeypatch.setattr(push, "now_utc", lambda: NIGHT)
    owner_client.post("/api/push/subscribe",
                      json={"endpoint": "https://push.example/1", "keys": {"p256dh": "p", "auth": "a"}})
    assert owner_client.post("/api/push/test").json() == {"sent": 1}


@pytest.fixture
def timers(monkeypatch):
    made = []

    class FakeTimer:
        def __init__(self, delay, fn, args=()):
            self.delay, self.fn, self.args, self.daemon, self.cancelled = delay, fn, args, False, False
            made.append(self)

        def start(self):
            pass

        def cancel(self):
            self.cancelled = True

    monkeypatch.setattr(push.threading, "Timer", FakeTimer)
    return made


def test_flush_sends_summary_at_window_end_without_a_later_event(subs, sent, timers):
    subs("https://push.example/1")
    _go("needs_answer", "t", "b", "/review?seg=needs", now=DAY)
    for m in (1, 2):
        push.notify("needs_answer", "t", "b", "/review?seg=needs", now=DAY + timedelta(minutes=m))
    [timer] = timers  # one flush per window
    assert timer.delay == 9 * 60 and timer.daemon and len(sent) == 1
    push._flush("needs_answer", DAY + timedelta(minutes=10)).result(timeout=5)
    assert json.loads(sent[1][1]) == {"title": "Jobs need answers", "body": "2 jobs need answers",
                                      "url": "/review?seg=needs"}


def test_flush_sends_nothing_when_nothing_folded(subs, sent, timers):
    subs("https://push.example/1")
    _go("applied", "t", "b", "/tracker", now=DAY)
    assert timers == [] and push._flush("applied", DAY + timedelta(minutes=10)) is None
    assert len(sent) == 1


def test_flush_in_quiet_hours_is_dropped(subs, sent, timers):
    subs("https://push.example/1")
    start = datetime(2026, 12, 11, 15, 25, tzinfo=timezone.utc)  # 20:55 IST
    _go("applied", "t", "b", "/tracker", now=start)
    push.notify("applied", "t", "b", "/tracker", now=start + timedelta(minutes=1))
    assert push._flush("applied", start + timedelta(minutes=10)) is None  # 21:05 IST
    assert len(sent) == 1

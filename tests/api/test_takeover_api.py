import base64
import json

import pytest
from itsdangerous import TimestampSigner
from starlette.websockets import WebSocketDisconnect

from jobapp.config import get_secret
from jobapp.models import Application, ApplicationEvent
from jobapp.takeover import TakeoverSession


def _cookie(email="owner@example.com"):
    data = base64.b64encode(json.dumps({"user": email}).encode())
    return TimestampSigner(get_secret("session_secret")).sign(data).decode()


def _db(session, app_id):
    session.expire_all()
    return session.get(Application, app_id)


def test_start_sets_takeover_queued_and_priority(owner_client, make_application, session):
    a = make_application(status="needs_answer")
    r = owner_client.post(f"/api/applications/{a.id}/takeover")
    assert r.status_code == 202 and r.json() == {"status": "takeover_queued"}
    row = _db(session, a.id)
    assert row.status == "takeover_queued" and row.priority
    card = owner_client.get(f"/api/applications/{a.id}").json()
    assert card["chips"] == ["takeover_queued"]


def test_second_takeover_is_a_409_and_so_is_an_ineligible_one(owner_client, make_application):
    a, b = make_application(status="needs_answer"), make_application(status="needs_answer")
    assert owner_client.post(f"/api/applications/{a.id}/takeover").status_code == 202
    r = owner_client.post(f"/api/applications/{b.id}/takeover")
    assert r.status_code == 409 and "already live" in r.json()["detail"]
    m = make_application(status="matched")
    assert owner_client.post(f"/api/applications/{m.id}/takeover").status_code == 409
    assert owner_client.post("/api/applications/9999/takeover").status_code == 404


def test_can_takeover_on_cards(owner_client, make_application):
    ok, no = make_application(status="needs_answer"), make_application(status="matched")
    assert owner_client.get(f"/api/applications/{ok.id}").json()["can_takeover"] is True
    assert owner_client.get(f"/api/applications/{no.id}").json()["can_takeover"] is False


def test_cancel_while_queued_restores_the_status_and_frees_the_slot(owner_client, make_application, session):
    a = make_application(status="failed")
    a.last_error = "CAPTCHA on Acme"
    session.commit()
    owner_client.post(f"/api/applications/{a.id}/takeover")
    assert owner_client.post(f"/api/takeover/{a.id}/cancel").status_code == 204
    assert _db(session, a.id).status == "failed"
    kinds = [(e.kind, e.detail) for e in _db(session, a.id).events]
    assert ("takeover_ended", "cancel") in kinds
    b = make_application(status="needs_answer")
    assert owner_client.post(f"/api/applications/{b.id}/takeover").status_code == 202


def test_done_and_cancel_are_idempotent_without_a_session(owner_client):
    assert owner_client.post("/api/takeover/5/done").status_code == 204
    assert owner_client.post("/api/takeover/5/cancel").status_code == 204


def test_done_and_cancel_reach_a_live_session(owner_client, make_application):
    a = make_application(status="needs_answer")
    owner_client.post(f"/api/applications/{a.id}/takeover")
    sess = owner_client.app.state.takeovers.get(a.id)
    owner_client.post(f"/api/takeover/{a.id}/done")
    assert sess._cancel_early is None  # done before the hand-over is a no-op, not a cancel


# -- the WebSocket ---------------------------------------------------------------------------------


def _ws(client, app_id, *, cookie=True, origin="http://testserver"):
    client.cookies.clear()
    if cookie:
        client.cookies.set("session", _cookie())
    headers = {"origin": origin} if origin else {}
    return client.websocket_connect(f"/api/takeover/{app_id}/stream", headers=headers)


def test_ws_without_the_session_cookie_closes_4401(client):
    with _ws(client, 1, cookie=False) as ws:
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_json()
    assert e.value.code == 4401


def test_ws_with_a_foreign_or_missing_origin_is_rejected(client):
    for origin in ("http://evil.example", None):
        with _ws(client, 1, origin=origin) as ws:
            with pytest.raises(WebSocketDisconnect) as e:
                ws.receive_json()
        assert e.value.code == 4403


def test_ws_for_an_unknown_session_says_ended(client, make_application):
    a = make_application(status="needs_answer")
    with _ws(client, a.id) as ws:
        assert ws.receive_json() == {"type": "state", "state": "ended", "reason": "cancel", "status": "needs_answer"}


def test_ws_waiting_state_input_ignored_and_cancel_ends_it(client, make_application, session):
    a = make_application(status="needs_answer")
    client.cookies.set("session", _cookie())
    assert client.post(f"/api/applications/{a.id}/takeover").status_code == 202
    with _ws(client, a.id) as ws:
        assert ws.receive_json() == {"type": "state", "state": "waiting"}
        ws.send_text(json.dumps({"type": "tap", "x": 1, "y": 1}))  # nothing handed over yet: ignored
        ws.send_text("not json")
        client.cookies.set("session", _cookie())
        assert client.post(f"/api/takeover/{a.id}/cancel").status_code == 204
        assert ws.receive_json() == {"type": "state", "state": "ended", "reason": "cancel", "status": "needs_answer"}

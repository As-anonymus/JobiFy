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


def test_done_before_the_handover_is_a_409_and_cancel_clears_priority(owner_client, make_application, session):
    a = make_application(status="needs_answer")
    owner_client.post(f"/api/applications/{a.id}/takeover")
    assert owner_client.post(f"/api/takeover/{a.id}/done").status_code == 409
    owner_client.post(f"/api/takeover/{a.id}/cancel")
    row = _db(session, a.id)
    assert row.status == "needs_answer" and not row.priority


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


def test_ws_binary_frame_is_ignored_and_scheme_must_match(client, make_application):
    a = make_application(status="needs_answer")
    client.cookies.set("session", _cookie())
    client.post(f"/api/applications/{a.id}/takeover")
    with _ws(client, a.id) as ws:
        assert ws.receive_json()["state"] == "waiting"
        ws.send_bytes(b"\x00\x01")
        ws.send_text(json.dumps({"type": "tap", "x": 1, "y": 1}))  # still connected
        client.cookies.set("session", _cookie())
        client.post(f"/api/takeover/{a.id}/cancel")
        assert ws.receive_json()["state"] == "ended"
    with _ws(client, a.id, origin="https://testserver") as ws:  # right host, wrong scheme
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_json()
    assert e.value.code == 4403


def test_ws_reconnect_after_the_end_reports_the_real_reason(client, make_application, session):
    a = make_application(status="applied")
    session.add(ApplicationEvent(application_id=a.id, kind="takeover_ended", source="naukri", detail="done"))
    session.commit()
    with _ws(client, a.id) as ws:
        assert ws.receive_json() == {"type": "state", "state": "ended", "reason": "done", "status": "applied"}


# -- company-site take over ------------------------------------------------------------------------------


class _StubSite:
    def __init__(self):
        self.runs = []

    async def run(self, app_id, sess):
        self.runs.append((app_id, sess))


def _site_app(make_application, session):
    a = make_application(status="matched")
    a.job.external_kind, a.job.external_url = "other", "https://jobs.example.com/apply/1"
    session.commit()
    return a


def test_site_start_sets_takeover_and_starts_the_runner(owner_client, make_application, session):
    stub = owner_client.app.state.site_takeover = _StubSite()
    a = _site_app(make_application, session)
    card = owner_client.get(f"/api/applications/{a.id}").json()
    assert card["can_takeover"] is True
    r = owner_client.post(f"/api/applications/{a.id}/takeover")
    assert r.status_code == 202 and r.json() == {"status": "takeover"}
    row = _db(session, a.id)
    assert row.status == "takeover" and "takeover_queued" in [e.kind for e in row.events]
    (app_id, sess), = stub.runs
    assert app_id == a.id and sess.site and sess.portal == "sites"
    assert "jobs.example.com" in sess.allowed_hosts and sess.resume_path is not None
    assert owner_client.post(f"/api/applications/{a.id}/takeover").status_code == 409


def test_site_start_refuses_linkedin_and_form_invites(owner_client, make_application, session):
    owner_client.app.state.site_takeover = _StubSite()
    a = _site_app(make_application, session)
    a.job.external_url = "https://www.linkedin.com/jobs/view/1"
    session.commit()
    assert owner_client.post(f"/api/applications/{a.id}/takeover").status_code == 409
    b = _site_app(make_application, session)
    b.job.invite_kind = "form"
    session.commit()
    assert owner_client.post(f"/api/applications/{b.id}/takeover").status_code == 409

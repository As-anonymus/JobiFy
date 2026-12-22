"""The installed app's first start: PIN, resume, Gmail app password."""
import io

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from jobapp.gmail import GmailNotConnected
from jobapp.main import create_app
from jobapp.models import AppSettings, ResumeVersion

HERE = "http://127.0.0.1"
NEW = {"email": "asha@example.com", "pin": "482913", "first_name": "Asha", "last_name": "Rao"}


def pdf(pages=1):
    from pypdf import PdfWriter

    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(200, 200)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


@pytest.fixture
def app(settings_factory, engine, fake_keyring, monkeypatch):
    monkeypatch.delenv("JOBAPP_SESSION_SECRET")
    monkeypatch.delenv("JOBAPP_GOOGLE_CLIENT_SECRET")
    return create_app(settings_factory(owner_email=""), engine=engine)


@pytest.fixture
def local(app):
    with TestClient(app, base_url=HERE) as c:
        yield c


def test_first_start_needs_nothing_and_signs_in(local, app, session, fake_keyring):
    assert local.get("/api/setup").json() == {"mode": "pin", "needs_setup": True, "here": True}
    assert local.get("/api/me").status_code == 401
    assert local.get("/auth/login", follow_redirects=False).headers["location"] == "/sign-in"
    assert local.post("/api/setup", json=NEW).status_code == 204
    assert local.get("/api/me").json()["email"] == "asha@example.com"
    assert app.state.settings.owner_email == "asha@example.com"
    assert session.get(AppSettings, 1).owner_name == "Asha Rao"
    assert len(fake_keyring[("jobapp", "session_secret")]) == 64
    assert local.get("/api/setup").json()["needs_setup"] is False
    assert local.get("/api/connections").json()["google"] is False
    steps = local.get("/api/setup/steps").json()
    assert steps["name"] and not steps["resume"] and not steps["search"] and not steps["gmail"]


def test_the_owner_is_known_again_after_a_restart(local, settings_factory, engine):
    local.post("/api/setup", json=NEW)
    again = create_app(settings_factory(owner_email=""), engine=engine)
    assert again.state.settings.owner_email == "asha@example.com"


@pytest.mark.parametrize("base,headers", [("http://evil.example", {}), ("https://mac.tail1.ts.net", {}),
                                          (HERE, {"X-Forwarded-For": "100.64.0.2"})])
def test_only_this_computer_can_set_it_up(app, base, headers):
    with TestClient(app, base_url=base) as c:
        assert c.get("/api/setup", headers=headers).json()["here"] is False
        assert c.post("/api/setup", json=NEW, headers=headers).status_code == 403
    assert not app.state.account.exists()


def test_a_second_setup_cannot_take_over(local, app):
    local.post("/api/setup", json=NEW)
    with TestClient(app, base_url=HERE) as other:
        assert other.post("/api/setup", json={**NEW, "pin": "739164"}).status_code == 400
        assert other.get("/api/me").status_code == 401


def test_sign_in_with_the_pin_and_the_lock(local, app):
    local.post("/api/setup", json=NEW)
    with TestClient(app, base_url="http://localhost") as phone:
        assert phone.post("/api/setup/sign-in", json={"pin": "482913"}).status_code == 204
        assert phone.get("/api/me").status_code == 200
        # A changed PIN signs the other device out, and keeps this one in.
        assert local.put("/api/setup/pin", json={"current": "482913", "new": "739164"}).status_code == 204
        assert local.get("/api/me").status_code == 200 and phone.get("/api/me").status_code == 401
        for _ in range(5):
            assert phone.post("/api/setup/sign-in", json={"pin": "482913"}).status_code == 403
        r = phone.post("/api/setup/sign-in", json={"pin": "739164"})
        assert r.status_code == 429 and "Try again in" in r.json()["detail"]


def test_setup_needs_sign_in_for_everything_else(local):
    for method, path in (("GET", "/api/setup/steps"), ("PUT", "/api/setup/resume"), ("PUT", "/api/setup/pin"),
                         ("PUT", "/api/connections/gmail")):
        assert local.request(method, path).status_code == 401


def test_resume_upload_is_byte_for_byte_and_a_new_one_keeps_the_old(local, app, session):
    local.post("/api/setup", json=NEW)
    one, two = pdf(1), pdf(2)
    assert local.put("/api/setup/resume", content=b"not a pdf").status_code == 400
    assert local.put("/api/setup/resume", content=b"%PDF-1.7 broken").status_code == 400
    assert not local.get("/api/setup/steps").json()["resume"]
    assert local.put("/api/setup/resume", content=one).status_code == 204
    assert app.state.settings.resume_path.read_bytes() == one
    assert local.put("/api/setup/resume", content=two).status_code == 204
    versions = list(session.scalars(select(ResumeVersion).order_by(ResumeVersion.number)))
    assert [(v.number, v.is_default) for v in versions] == [(1, False), (2, True)]
    from jobapp.resume_versions import resume_for

    assert resume_for(session, None, app.state.settings).read_bytes() == two
    assert app.state.settings.resume_path.read_bytes() == one


class FakeImap:
    error = None
    seen = []

    def __init__(self, address, password):
        self.seen.append((address, password()))

    async def check(self):
        if self.error:
            raise self.error

    def close(self):
        pass


def test_gmail_app_password_is_tried_then_kept(local, app, session, fake_keyring):
    local.post("/api/setup", json=NEW)
    app.state.imap_gmail, FakeImap.seen = FakeImap, []
    key = ("jobapp", "gmail_app_password")
    r = local.put("/api/connections/gmail", json={"app_password": "my real password!"})
    assert r.status_code == 400 and "real password" not in r.text and not FakeImap.seen
    for error, code in ((GmailNotConnected("x"), 400), (httpx.ConnectError("x"), 503)):
        FakeImap.error = error
        assert local.put("/api/connections/gmail", json={"app_password": "abcd efgh ijkl mnop"}).status_code == code
        assert key not in fake_keyring
    FakeImap.error = None
    assert local.put("/api/connections/gmail", json={"app_password": "abcd efgh ijkl mnop"}).status_code == 204
    assert FakeImap.seen[-1] == ("asha@example.com", "abcdefghijklmnop") and fake_keyring[key] == "abcdefghijklmnop"
    assert local.get("/api/connections").json()["gmail"] == {"connected": True, "can_send": True}
    assert "abcdefghijklmnop" not in local.get("/api/connections").text
    assert local.delete("/api/connections/gmail").status_code == 204 and key not in fake_keyring


def test_quit_only_in_the_installed_app_and_never_mid_application(local, monkeypatch, make_application, session):
    from jobapp.api import setup

    closed = []
    monkeypatch.setattr(setup.signal, "raise_signal", closed.append)
    local.post("/api/setup", json=NEW)
    assert local.post("/api/setup/quit").status_code == 409
    monkeypatch.setattr(setup, "PACKAGED", True)
    app = make_application(status="applying")
    assert local.post("/api/setup/quit").status_code == 409 and not closed
    app.status = "applied"
    session.commit()
    assert local.post("/api/setup/quit").status_code == 202 and closed


def test_with_google_sign_in_nothing_changes(client, owner_client):
    assert client.get("/api/setup").json()["mode"] == "google"
    assert client.post("/api/setup", json=NEW).status_code == 409
    assert client.post("/api/setup/sign-in", json={"pin": "482913"}).status_code == 409
    assert owner_client.put("/api/connections/gmail", json={"app_password": "abcdefghijklmnop"}).status_code == 409
    assert owner_client.get("/api/connections").json()["google"] is True


def test_google_without_its_owner_is_refused(settings_factory):
    with pytest.raises(ValueError):
        settings_factory(owner_email="", google_client_id="x.apps.googleusercontent.com")

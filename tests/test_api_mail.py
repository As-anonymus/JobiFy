from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from jobapp.models import AnswerEntry, AppSettings, Mail, Profile

T = datetime(2026, 12, 7, 5, 0, tzinfo=timezone.utc)


def _setup(session, make_application, emails=("rec@acme.test",), template="Hi {name}", name=True, **kw):
    profile = Profile(name="P", email_template=template)
    session.add(profile)
    session.flush()
    app = make_application(status="applied", profile=profile, **kw)
    app.job.emails = list(emails)
    if name:
        for label, ans in (("First name", "Test"), ("Last name", "Owner")):
            session.scalar(select(AnswerEntry).where(AnswerEntry.label == label)).answer = ans
    session.commit()
    return app


def _mail(session, app, **kw):
    m = Mail(application_id=app.id, to_addr="rec@acme.test", subject="s", **kw)
    session.add(m)
    session.commit()
    return m


def test_list_buckets_and_counts(owner_client, session, make_application):
    def mk(company, **kw):
        return _mail(session, make_application(company=company), **kw)

    mk("A", state="sent", sent_at=T, thread_id="t1", followup_state="due")
    mk("B", state="sent", sent_at=T, followup_state="sent", followup_sent_at=T)
    mk("C", state="replied", sent_at=T, replied_at=T, reply_snippet="call me", followup_state="cancelled")
    mk("D", state="failed", error="Gmail rejected the message (400)")
    mk("E", state="pending", error="Resume file not found")
    mk("F", state="pending")
    data = owner_client.get("/api/mail").json()
    assert data["counts"] == {"waiting": 1, "followed_up": 1, "replied": 1, "problem": 2, "queued": 1}
    by = {k: [i["company"] for i in owner_client.get(f"/api/mail?state={k}").json()["items"]]
          for k in ("waiting", "followed_up", "replied", "problem")}
    assert {k: sorted(v) for k, v in by.items()} == {
        "waiting": ["A"], "followed_up": ["B"], "replied": ["C"], "problem": ["D", "E"]}
    a = owner_client.get("/api/mail?state=waiting").json()["items"][0]
    assert a["gmail_url"] == "https://mail.google.com/mail/u/0/#all/t1" and a["role"] == "Data Scientist"
    assert a["sent_at"].startswith("2026-12-07T05:00:00")
    assert owner_client.get("/api/mail?state=bogus").status_code == 422
    assert owner_client.get("/api/mail?state=replied").json()["items"][0]["reply_snippet"] == "call me"


def test_manual_send_creates_pending_mail(owner_client, session, make_application):
    app = _setup(session, make_application)
    r = owner_client.post(f"/api/applications/{app.id}/mail")
    assert r.status_code == 201
    body = r.json()
    assert body["state"] == "pending" and body["to_addr"] == "rec@acme.test" and body["application_id"] == app.id
    assert owner_client.post(f"/api/applications/{app.id}/mail").status_code == 409
    detail = owner_client.get(f"/api/applications/{app.id}").json()
    assert detail["mail"]["id"] == body["id"]


def test_manual_send_409_without_address_400_without_template_or_name(owner_client, session, make_application):
    assert owner_client.post("/api/applications/999/mail").status_code == 404
    none = _setup(session, make_application, emails=())
    assert owner_client.post(f"/api/applications/{none.id}/mail").status_code == 409
    no_template = _setup(session, make_application, template=" ")
    assert owner_client.post(f"/api/applications/{no_template.id}/mail").status_code == 400
    ok = _setup(session, make_application)
    for entry in session.scalars(select(AnswerEntry).where(AnswerEntry.label.in_(("First name", "Last name")))):
        entry.answer = ""
    session.commit()
    assert owner_client.post(f"/api/applications/{ok.id}/mail").status_code == 400


def test_settings_round_trip_of_mail_fields(owner_client):
    s = owner_client.get("/api/settings/app").json()
    assert (s["mail_enabled"], s["followup_days"], s["gmail_can_send"]) == (False, 4, False)
    assert "{role}" in s["followup_template"]  # the default shows when none is saved
    body = {"daily_mail_cap": 15, "tailor_enabled": False, "mail_enabled": True, "followup_days": 7,
            "followup_template": "Ping {name}"}
    out = owner_client.put("/api/settings/app", json=body).json()
    assert (out["mail_enabled"], out["followup_days"], out["followup_template"]) == (True, 7, "Ping {name}")
    out = owner_client.put("/api/settings/app", json={"daily_mail_cap": 15, "tailor_enabled": False}).json()
    assert (out["mail_enabled"], out["followup_days"], out["followup_template"]) == (True, 7, "Ping {name}")
    assert owner_client.put("/api/settings/app", json={**body, "followup_days": 15}).status_code == 422
    assert owner_client.put("/api/settings/app", json={**body, "followup_days": 0}).status_code == 422
    out = owner_client.put("/api/settings/app", json={**body, "followup_template": ""}).json()
    assert "{role}" in out["followup_template"]


def test_connections_can_send(owner_client, session, fake_keyring):
    fake_keyring[("jobapp", "gmail_refresh_token")] = "x"
    assert owner_client.get("/api/connections").json()["gmail"] == {"connected": True, "can_send": False}
    session.get(AppSettings, 1).gmail_can_send = True
    session.commit()
    assert owner_client.get("/api/connections").json()["gmail"] == {"connected": True, "can_send": True}

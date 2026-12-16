"""Compose with AI: the AI writes [[blanks]] for asked details; the bank fills them on this Mac; the owner
edits and sends. Bank values never reach the AI."""
import json

import httpx
from sqlalchemy import select

from jobapp.models import AnswerEntry, AppSettings, Mail

POST = ("We are hiring! 1) ML Engineer (3-5 yrs, Python, LLMs) 2) Java Developer (5+ yrs). "
        "Send your resume to hr@acme.test with current CTC, notice period and your LinkedIn.")
SECRET_CTC = "23 LPA"


def _ai(seen, body=None):
    reply = {"role": "ML Engineer", "subject": "Application for ML Engineer",
             "body": body or ("Hello,\n\nI'd like to apply for the ML Engineer role. I build LLM products in Python "
                              "and my resume is attached for your review.\n\nDetail name: [[Current CTC]]\n\nRegards,\n[[Rahul]]"),
             "details": ["Current CTC", "Notice period", "LinkedIn profile", "Expected CTC", "Rahul 3"]}

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "Sure:\n" + json.dumps(reply)}}]})
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _setup(owner_client, session, make_application, seen, **kw):
    s = session.get(AppSettings, 1) or AppSettings(id=1)
    s.ai_use_local, s.ai_local_model = True, "gemma-small"
    session.add(s)
    for label, ans in (("First name", "Test"), ("Last name", "Owner"), ("Notice period", "30 days")):
        session.scalar(select(AnswerEntry).where(AnswerEntry.label == label)).answer = ans
    session.add(AnswerEntry(label="Current CTC", answer=SECRET_CTC, aliases=["current ctc"], kind="text", sensitive=True))
    app = make_application(status="matched")
    app.job.portal, app.job.description, app.job.emails = "linkedin_posts", POST, ["hr@acme.test", "jobs@acme.test"]
    session.commit()
    owner_client.app.state.ai_http = _ai(seen, **kw)
    return app


def test_draft_fills_blanks_from_the_bank_and_lists_the_rest(owner_client, session, make_application):
    seen = []
    app = _setup(owner_client, session, make_application, seen)
    d = owner_client.post(f"/api/applications/{app.id}/mail/draft").json()
    assert d["to_options"] == ["hr@acme.test", "jobs@acme.test"] and d["subject"] == "Application for ML Engineer"
    assert "Current CTC: 23 LPA" in d["body"] and "Notice period: 30 days" in d["body"]
    assert d["body"].rstrip().endswith("Test Owner")
    assert d["missing"] == ["LinkedIn profile"] and "LinkedIn profile: [[LinkedIn profile]]" in d["body"]
    assert "Expected CTC" not in d["body"]  # the post never asked for it
    assert "Detail name" not in d["body"] and "Rahul" not in d["body"]  # the model's stray lines are dropped
    assert SECRET_CTC not in json.dumps(seen)  # the bank's values never reach the AI
    assert session.scalar(select(Mail.id)) is None  # a draft sends and saves nothing


def test_send_needs_every_blank_filled_and_saves_typed_details(owner_client, session, make_application):
    seen = []
    app = _setup(owner_client, session, make_application, seen)
    body = "Hello, please find my resume attached.\nLinkedIn: [[LinkedIn profile]]\nRegards, Test Owner"
    r = owner_client.post(f"/api/applications/{app.id}/mail", json={"to_addr": "hr@acme.test", "subject": "Hi", "body": body})
    assert r.status_code == 422 and "detail" in r.json()["detail"]
    r = owner_client.post(f"/api/applications/{app.id}/mail", json={
        "to_addr": "jobs@acme.test", "subject": "Application for ML Engineer",
        "body": body.replace("[[LinkedIn profile]]", "linkedin.com/in/test"), "facts": {"LinkedIn profile": "linkedin.com/in/test"}})
    assert r.status_code == 201 and r.json()["to_addr"] == "jobs@acme.test" and r.json()["state"] == "pending"
    mail = session.scalar(select(Mail))
    assert "linkedin.com/in/test" in mail.body and mail.subject == "Application for ML Engineer"
    assert any(e.answer == "linkedin.com/in/test" for e in session.scalars(select(AnswerEntry)))


def test_send_only_to_the_posts_addresses(owner_client, session, make_application):
    app = _setup(owner_client, session, make_application, [])
    r = owner_client.post(f"/api/applications/{app.id}/mail", json={
        "to_addr": "someone@else.test", "subject": "Hi", "body": "Hello, my resume is attached. Regards, Test Owner"})
    assert r.status_code == 422


def test_an_unreadable_ai_reply_is_a_clean_error(owner_client, session, make_application):
    app = _setup(owner_client, session, make_application, [])
    def handler(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": "I can't help with that."}}]})
    owner_client.app.state.ai_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    r = owner_client.post(f"/api/applications/{app.id}/mail/draft")
    assert r.status_code == 502 and "Rewrite" in r.json()["detail"]


def test_a_linkedin_post_mail_invite_offers_every_address_in_the_post(owner_client, session, make_application):
    app = _setup(owner_client, session, make_application, [])
    app.job.emails = []
    app.job.invite_kind, app.job.invite_reply_to = "mail", "hr@acme.test"
    app.job.invite_message = POST + " Freshers write to campus@acme.test."
    session.commit()
    d = owner_client.post(f"/api/applications/{app.id}/mail/draft").json()
    assert d["to_options"] == ["hr@acme.test", "campus@acme.test"]
    r = owner_client.post(f"/api/applications/{app.id}/mail", json={
        "to_addr": "campus@acme.test", "subject": "Application", "body": "Hello, my resume is attached. Regards, Test Owner"})
    assert r.status_code == 201

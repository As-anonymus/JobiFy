"""Instahyre's Inbox: parsing (shapes as observed live 2026-12-20, names made up), storing, the API and the scan step."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from jobapp.models import Application, PortalMessage
from jobapp.portal_inbox import known_conv_keys, store_messages
from jobapp.portals.instahyre.inbox import links_in, parse_conversations, parse_messages

NOW = datetime(2026, 12, 20, 6, 0, tzinfo=timezone.utc)

CONVS = {"objects": [{
    "resource_uri": "/api/v1/inbox_page/candidate_conversation/111", "conv_display_name": "Riya Recruiter",
    "latest_message": "Riya: Hi, Thanks for showing interest in working with Acme Games.", "latest_msg_at": "Dec 18",
    "opportunity_id": 9000001, "is_latest_msg_read": True, "job_title": "Acme Games - Data Scientist",
    "id": 111, "job_id": 4242}], "meta": {"next": None}}

MSGS = {"objects": [
    {"id": 501, "is_owner": False, "show_message": True, "subject": "Interested in an opportunity at Acme Games?",
     "from_user": {"full_name": "Riya Recruiter", "email": "riya@example.com"},
     "content_html": '<html><body><div>Hi, </div><div>Please complete a questionnaire.</div>'
                     '<div><a href="https://www.instahyre.com/questionnaire/1/9000001" target="_blank">Click here to '
                     'open questionnaire</a></div><a href="javascript:alert(1)">x</a></body></html>',
     "created_at_date_time": "2026-12-18T18:08:28.126369+00:00", "conversation_id": 111},
    {"id": 502, "is_owner": True, "show_message": True, "subject": "Re", "from_user": {"full_name": "Me"},
     "content_html": "<div>Thanks</div>", "created_at_date_time": "2026-12-19T10:00:00+00:00"},
]}


def test_conversations_split_company_and_role():
    [c] = parse_conversations(CONVS)
    assert (c.id, c.job_id, c.company, c.job_title) == ("111", "4242", "Acme Games", "Data Scientist")
    assert c.url == "https://www.instahyre.com/candidate/inbox/4242/9000001/"
    assert parse_conversations({"objects": "nope"}) == [] and parse_conversations(None) == []


def test_messages_keep_the_recruiters_text_and_web_links_only():
    [c] = parse_conversations(CONVS)
    [m] = parse_messages(MSGS, c)  # the owner's own reply is left out
    assert m.message_id == "501" and m.sender == "Riya Recruiter"
    assert m.text == "Hi,\nPlease complete a questionnaire.\nClick here to open questionnaire\nx"
    assert m.links == ({"text": "Click here to open questionnaire",
                        "url": "https://www.instahyre.com/questionnaire/1/9000001"},)
    assert m.sent_at == datetime(2026, 12, 18, 18, 8, 28, 126369, tzinfo=timezone.utc)
    assert links_in('<a href="mailto:x@y.z">mail</a>') == ()


def test_storing_matches_the_job_and_reads_a_conversation_once(session, make_job):
    job = make_job(portal="instahyre", portal_job_id="4242", company="Acme Games", title="Data Scientist")
    app = Application(job_id=job.id, status="applied")
    session.add(app)
    session.commit()
    [c] = parse_conversations(CONVS)
    msgs = parse_messages(MSGS, c)
    assert store_messages(session, "instahyre", msgs, NOW) == 1
    row = session.scalar(select(PortalMessage))
    assert (row.application_id, row.state, row.company) == (app.id, "new", "Acme Games")
    assert known_conv_keys(session, "instahyre") == {("111", c.key)}
    assert store_messages(session, "instahyre", msgs, NOW) == 0  # stored once
    assert len(session.scalars(select(PortalMessage)).all()) == 1


def test_an_old_message_is_kept_but_not_news(session):
    [c] = parse_conversations(CONVS)
    msgs = parse_messages(MSGS, c)
    assert store_messages(session, "instahyre", msgs, NOW + timedelta(days=30)) == 0
    row = session.scalar(select(PortalMessage))
    assert row.state == "done" and row.application_id is None and row.company == "Acme Games"


def test_api_lists_new_messages_and_done_hides_them(owner_client, session, make_application):
    app = make_application(status="applied")
    session.add(PortalMessage(portal="instahyre", message_id="9", conv_id="1", application_id=app.id,
                              company="Acme", job_title="DS", sender="Riya", subject="Hi", text="Fill this",
                              links=[{"text": "Open", "url": "https://www.instahyre.com/questionnaire/1/2"}],
                              url="https://www.instahyre.com/candidate/inbox/", sent_at=NOW))
    session.commit()
    [m] = owner_client.get("/api/messages").json()
    assert m["links"][0]["url"].endswith("/questionnaire/1/2") and m["application_id"] == app.id
    detail = owner_client.get(f"/api/applications/{app.id}").json()
    assert [x["text"] for x in detail["messages"]] == ["Fill this"]
    assert owner_client.post(f"/api/messages/{m['id']}/done").status_code == 204
    assert owner_client.get("/api/messages").json() == []
    assert len(owner_client.get(f"/api/applications/{app.id}").json()["messages"]) == 1  # still on the job page
    assert owner_client.post("/api/messages/999/done").status_code == 404

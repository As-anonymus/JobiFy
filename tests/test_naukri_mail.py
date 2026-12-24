"""Recruiter mail passed on by Naukri (live 2026-12-21): HTML only, a form to fill, shown as a message."""
import asyncio
from datetime import datetime, timezone

import httpx
import pytest
from sqlalchemy.orm import Session

from jobapp import db, naukri_mail
from jobapp.inbox import InboxSorter
from jobapp.models import MailSignal, PortalMessage
from jobapp.portals.text import html_text

SENDER = "Asha Rao <ashar@messages.naukri.com>"
HTML = """<html><head><style>.x{color:red}</style></head><body style="background:#f6f4f4;">
<div style="font-size:0.1px;"><img src="https://tr.naukri.com/v0/comm/open?data=abc" height="0px"></div>
<table><tr><td><a href="https://www.naukri.com/app">Get app</a></td></tr>
<tr><td>Hi Sam,<br>Thank you for your interest in the Sr. ML Engineer position at Acme Health .
To proceed with your application, please complete the form linked below with additional details:
<a href="https://www.naukri.com/redirect?u=x">https://forms.cloud.microsoft/r/AbC123</a></td></tr>
<tr><td>Regards, Acme Health HR Team</td></tr>
<tr><td>Applies are a click away on the Naukri app</td></tr>
<tr><td><a href="https://www.naukri.com/unsub">Unsubscribe</a> | Report a problem. Visit https://www.naukri.com/terms</td></tr>
</table></body></html>"""
SUBJECT = "Your application for Sr.  ML Engineer at Acme Health"


@pytest.fixture
def engine(tmp_path):
    """A file, as live: the shared in-memory connection lets the app's own start undo a save halfway (1 run in 40)."""
    eng = db.make_engine(f"sqlite:///{tmp_path / 'mail.db'}")
    db.init_db(eng)
    yield eng
    eng.dispose()


class FakeGmail:
    def __init__(self, messages):
        self.messages = messages

    async def search(self, q, max_results=10):
        return list(self.messages)

    async def get_text(self, mid):
        return self.messages[mid]

    async def internal_date(self, mid):
        return datetime.now(timezone.utc)


def _down():
    def handler(request):
        raise httpx.ConnectError("refused")
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_html_mail_reads_as_words():
    text = html_text(HTML)
    assert "complete the form" in text and "<" not in text and "color:red" not in text
    assert html_text("plain words") == "plain words"


def test_reads_the_recruiters_words_and_form_not_naukris():
    mail = naukri_mail.read(SENDER, SUBJECT, html_text(HTML))
    assert (mail.sender, mail.company, mail.role) == ("Asha Rao", "Acme Health", "Sr. ML Engineer")
    assert mail.links == ({"text": "Open form", "url": "https://forms.cloud.microsoft/r/AbC123"},)
    assert "Applies are a click away" not in mail.text and not mail.text.startswith("Get app")
    assert naukri_mail.read("Naukri <jobalert@naukri.com>", SUBJECT, "x") is None


def test_shows_as_a_message_on_the_application_without_the_local_model(owner_client, session, engine, make_application):
    other = make_application(status="applied", title="Data Scientist", company="Acme Health")
    app = make_application(status="applied", title="Senior Machine Learning Engineer", company="Acme Health")
    gmail = FakeGmail({"m1": (SENDER, SUBJECT, HTML)})
    sorter = InboxSorter(lambda: Session(engine), lambda: gmail, http=_down())
    assert asyncio.run(sorter.run_once()) == {"read": 1, "signals": 0, "messages": 1}
    msg = session.query(PortalMessage).one()
    assert (msg.portal, msg.application_id, msg.state) == ("naukri", app.id, "new")
    assert msg.url == "https://mail.google.com/mail/u/0/#all/m1"
    assert owner_client.get("/api/messages").json()[0]["links"][0]["url"].startswith("https://forms.cloud")
    assert owner_client.get(f"/api/applications/{app.id}").json()["messages"][0]["id"] == msg.id
    assert owner_client.get(f"/api/applications/{other.id}").json()["messages"] == []
    assert asyncio.run(sorter.run_once()) == {"read": 0, "signals": 0}  # once only


def test_mail_set_aside_earlier_becomes_a_message(session, engine):
    session.add(MailSignal(gmail_id="m1", kind="other", state="ignored", sender=SENDER, subject=SUBJECT,
                           evidence="", received_at=datetime.now(timezone.utc), outreach_checked=True))
    session.commit()
    sorter = InboxSorter(lambda: Session(engine), lambda: FakeGmail({"m1": (SENDER, SUBJECT, HTML)}), http=_down())
    asyncio.run(sorter.run_once())
    session.expire_all()
    assert session.query(PortalMessage).one().company == "Acme Health"
    assert session.query(MailSignal).one().kind == "message"

"""Inbox sorter: emails about applications, sorted on this Mac; suggest-only (Home asks, the owner taps)."""
import asyncio
import json
from datetime import datetime, timezone

import httpx
from sqlalchemy.orm import Session

from jobapp import inbox
from jobapp.inbox import InboxSorter, classify, company_keys, match_application
from jobapp.models import Application, Job, MailSignal

REJECT = ("Thank you for your interest in the Data Scientist role. After careful review we have decided "
          "to move forward with other candidates at this time.")


class FakeGmail:
    def __init__(self, messages):
        self.messages = messages  # id -> (from, subject, body)

    async def search(self, q, max_results=10):
        return list(self.messages)

    async def get_text(self, mid):
        return self.messages[mid]

    async def internal_date(self, mid):
        return datetime(2026, 12, 16, 9, tzinfo=timezone.utc)


def _llm(reply):
    def handler(request):
        return httpx.Response(200, json={"message": {"content": json.dumps(reply)}})
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_company_keys_use_a_distinctive_first_word_only():
    assert company_keys("Expedia Group") == ["expedia group", "expedia"]
    assert company_keys("Global Data Services Pvt Ltd") == ["global data services"]
    assert company_keys("LTM") == ["ltm"]


def test_classify_needs_the_emails_own_words():
    ok = asyncio.run(classify("Optum <no-reply@optum.com>", "Your application", REJECT, None,
                              _llm({"kind": "rejection", "evidence": "we have decided to move forward with other candidates"})))
    assert ok[0] == "rejection"
    invented = asyncio.run(classify("Optum", "Your application", REJECT, None,
                                    _llm({"kind": "offer", "evidence": "We are delighted to offer you the role"})))
    assert invented == ("other", "")
    assert asyncio.run(classify("x", "y", "z", None, _llm({"kind": "received", "evidence": ""}))) == ("other", "")


def test_no_local_model_reads_nothing(session, engine, make_application):
    def down(request):
        raise httpx.ConnectError("refused")
    app = make_application(status="applied")
    gmail = FakeGmail({"m1": (f"{app.job.company} <jobs@x.com>", "Update", REJECT)})
    sorter = InboxSorter(lambda: Session(engine), lambda: gmail, http=httpx.AsyncClient(transport=httpx.MockTransport(down)))
    assert asyncio.run(sorter.run_once()) == {"read": 0, "signals": 0}
    assert session.query(MailSignal).count() == 0  # tried again on a later pass


def test_a_rejection_shows_on_home_and_marks_the_tracker_only_on_a_tap(owner_client, session, engine, make_application, monkeypatch):
    monkeypatch.setattr(inbox.push, "notify", lambda *a, **k: None)
    app = make_application(status="applied")
    other_id = make_application(status="applied", company="Zeta Systems").id
    gmail = FakeGmail({
        "m1": (f"{app.job.company} <no-reply@greenhouse.io>", "Your application", REJECT),
        "m2": ("LinkedIn <jobs-noreply@linkedin.com>", "10 new jobs for you", "Data Scientist at Somewhere Else"),
    })
    sorter = InboxSorter(lambda: Session(engine), lambda: gmail,
                         http=_llm({"kind": "rejection", "evidence": "we have decided to move forward with other candidates"}))
    assert asyncio.run(sorter.run_once()) == {"read": 2, "signals": 1}
    assert asyncio.run(sorter.run_once()) == {"read": 0, "signals": 0}  # never read twice
    session.expire_all()
    assert session.get(Application, app.id).status == "applied"  # nothing changes by itself
    rows = owner_client.get("/api/inbox/signals").json()
    assert [(r["application_id"], r["mark_as"]) for r in rows] == [(app.id, "rejected")]
    assert owner_client.post(f"/api/inbox/signals/{rows[0]['id']}/accept").json() == {"status": "rejected"}
    session.expire_all()
    assert session.get(Application, app.id).status == "rejected"
    assert session.get(Application, other_id).status == "applied"
    assert owner_client.get("/api/inbox/signals").json() == []


def test_dismiss_hides_it(owner_client, session, make_application):
    app = make_application(status="applied")
    s = MailSignal(gmail_id="m9", application_id=app.id, kind="interview", state="new", evidence="x")
    session.add(s)
    session.commit()
    assert owner_client.post(f"/api/inbox/signals/{s.id}/dismiss").status_code == 204
    assert owner_client.get("/api/inbox/signals").json() == []
    session.expire_all()
    assert session.get(Application, app.id).status == "applied"


def test_an_invite_to_apply_is_not_an_interview():
    body = "Job invite from recruiter. Apply now! You've been chosen from a large pool of jobseekers for this role."
    got = asyncio.run(classify("Naukri <info@naukri.com>", "Job invite", body, None,
                               _llm({"kind": "interview", "evidence": "Job invite from recruiter. Apply now!"})))
    assert got == ("other", "")


def test_a_verdict_needs_its_own_kind_of_words():
    body = "Hi there, we saw your profile and you would be a great fit! Let us know."
    got = asyncio.run(classify("TE <jobs@te.com>", "Hello", body, None,
                               _llm({"kind": "interview", "evidence": "you would be a great fit!"})))
    assert got == ("other", "")


def test_a_shortlist_is_news_even_in_two_words():
    body = "You're shortlisted for AI Architect at Careerfit.ai. The hiring team will reach out with next steps."
    got = asyncio.run(classify("Careerfit <jobs@careerfit.ai>", "You're shortlisted: AI Architect", body, None,
                               _llm({"kind": "shortlisted", "evidence": "You're shortlisted"})))
    assert got == ("shortlisted", "You're shortlisted")
    two = asyncio.run(classify("x", "Hello", "Great fit indeed, we loved your profile.", None,
                               _llm({"kind": "interview", "evidence": "Great fit"})))
    assert two == ("other", "")  # two words still need their kind's own words


def test_two_emails_with_the_same_news_are_one_card(owner_client, session, make_application):
    app = make_application(status="applied")
    for i in (1, 2):
        session.add(MailSignal(gmail_id=f"r{i}", application_id=app.id, kind="rejection", state="new", evidence="x", subject="s"))
    session.commit()
    rows = owner_client.get("/api/inbox/signals").json()
    assert len(rows) == 1
    owner_client.post(f"/api/inbox/signals/{rows[0]['id']}/dismiss")
    assert owner_client.get("/api/inbox/signals").json() == []

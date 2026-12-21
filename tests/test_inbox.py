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


def test_a_questionnaire_is_a_test_to_do():
    # Instahyre, live 2026-12-18: the model said assessment but the quote's word wasn't a known cue.
    body = ("Hi, Thanks for showing interest in working with Medlify. As part of the application process, "
            "we would like you to complete a questionnaire.")
    said = {"kind": "assessment", "evidence": "As part of the application process, we would like you to complete a questionnaire."}
    assert asyncio.run(classify("Asha Rao <messages@instahyre.com>", "Medlify", body, None, _llm(said)))[0] == "assessment"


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


# --- v1.7.0: a recruiter reaching out about a role, with no application yet ---

OUTREACH_BODY = ("Hi, I came across your profile and we are hiring a Senior ML Engineer at Medlify in Bangalore. "
                 "Would you be interested in this opportunity? Please share your updated resume.")
OUTREACH_FROM = "Asha Rao <asha.rao@medlify.in>"
OUTREACH_REPLY = {"outreach": True, "company": "Medlify", "role": "Senior ML Engineer",
                  "evidence": "we are hiring a Senior ML Engineer at Medlify in Bangalore"}


def _two_llms(outreach, kind=None):
    """The outreach question gets `outreach`, the application sorter gets `kind`."""
    def handler(request):
        system = json.loads(request.content)["messages"][0]["content"]
        reply = outreach if system.startswith("You read one email") else (kind or {"kind": "other", "evidence": ""})
        return httpx.Response(200, json={"message": {"content": json.dumps(reply)}})
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_outreach_filter_skips_job_sites_and_no_reply_senders():
    assert inbox.maybe_outreach(OUTREACH_FROM, "Job Opportunity_Senior ML Engineer", OUTREACH_BODY)
    assert not inbox.maybe_outreach("Naukri <info@naukri.com>", "Job opportunity", OUTREACH_BODY)
    assert not inbox.maybe_outreach("Jobs <jobs-noreply@linkedin.com>", "New role", OUTREACH_BODY)
    assert not inbox.maybe_outreach("Team <no-reply@acme.com>", "Opening", OUTREACH_BODY)
    assert not inbox.maybe_outreach(OUTREACH_FROM, "Lunch on Friday?", "See you at noon.")


def test_outreach_filter_lets_through_a_recruiter_writing_via_a_job_site():
    # Instahyre relays a recruiter's message from messages@; Naukri from name+base64(domain)@naukri.com.
    subj = "Asha, interested in an opportunity at Medlify (Bangalore)?"
    assert inbox.maybe_outreach("Asha Rao <messages@instahyre.com>", subj, OUTREACH_BODY)
    assert inbox.maybe_outreach("Medlify <asha.raobWVkbGlmeS5leGFtcGxl@naukri.com>", "Job | ML Engineer", OUTREACH_BODY)
    assert not inbox.maybe_outreach('"Instahyre.com" <noreply@instahyre.com>', "Opportunity", OUTREACH_BODY)
    assert not inbox.maybe_outreach("Naukri <donotreply@naukri.com>", "Hiring for ML", OUTREACH_BODY)
    assert not inbox.maybe_outreach("Naukri <naukrialerts@jobs.naukri.com>", "Jobs for you", OUTREACH_BODY)
    assert not inbox.maybe_outreach("Naukri <recommendations@naukri.com>", "Job openings", OUTREACH_BODY)


def test_outreach_via_naukri_names_the_recruiting_company_not_the_site():
    # Live 2026-12-19: the model named "Naukri" / "Pro Nvite"; Naukri puts the company in the sender's name.
    sender = "Medlify <asha.raobWVkbGlmeS5leGFtcGxl@naukri.com>"
    body = "Job invite from recruiter. Medlify is hiring a Senior ML Engineer. Apply now on Naukri, Pro Nvite."
    for site in ("Naukri", "Pro Nvite"):
        said = {"outreach": True, "company": site, "role": "Senior ML Engineer", "evidence": "Medlify is hiring a Senior ML Engineer"}
        got = asyncio.run(inbox.classify_outreach(sender, "Job | Senior ML Engineer", body, None, _llm(said)))
        assert got and got[0] == "Medlify"
    said = {"outreach": True, "company": "Instahyre", "role": "", "evidence": "Medlify is hiring a Senior ML Engineer"}
    assert asyncio.run(inbox.classify_outreach("Asha Rao <messages@instahyre.com>", "Job", body + " Instahyre",
                                               None, _llm(said))) is False


def test_outreach_needs_the_company_and_the_emails_own_words():
    got = asyncio.run(inbox.classify_outreach(OUTREACH_FROM, "Opportunity", OUTREACH_BODY, None, _llm(OUTREACH_REPLY)))
    assert got == ("Medlify", "Senior ML Engineer", OUTREACH_REPLY["evidence"])
    invented = {**OUTREACH_REPLY, "company": "Google"}
    assert asyncio.run(inbox.classify_outreach(OUTREACH_FROM, "Opportunity", OUTREACH_BODY, None, _llm(invented))) is False
    made_up = {**OUTREACH_REPLY, "evidence": "We would love to offer you a job today"}
    assert asyncio.run(inbox.classify_outreach(OUTREACH_FROM, "Opportunity", OUTREACH_BODY, None, _llm(made_up))) is False
    no = {"outreach": False}
    assert asyncio.run(inbox.classify_outreach(OUTREACH_FROM, "Opportunity", OUTREACH_BODY, None, _llm(no))) is False


def test_outreach_card_adds_to_tracker_and_later_mail_is_matched(owner_client, session, engine, monkeypatch):
    monkeypatch.setattr(inbox.push, "notify", lambda *a, **k: None)
    gmail = FakeGmail({"m1": (OUTREACH_FROM, "Job Opportunity_Senior ML Engineer", OUTREACH_BODY)})
    sorter = InboxSorter(lambda: Session(engine), lambda: gmail, http=_two_llms(OUTREACH_REPLY))
    assert asyncio.run(sorter.run_once()) == {"read": 1, "signals": 1}  # no applications at all: still read
    rows = owner_client.get("/api/inbox/signals").json()
    assert [(r["kind"], r["company"], r["title"], r["sender"]) for r in rows] == [
        ("outreach", "Medlify", "Senior ML Engineer", "Asha Rao")]
    app_id = owner_client.post(f"/api/inbox/signals/{rows[0]['id']}/track").json()["application_id"]
    assert owner_client.get("/api/inbox/signals").json() == []
    app = session.get(Application, app_id)
    assert (app.status, app.job.company, app.job.found_via, app.job.emails) == (
        "applied", "Medlify", "recruiter_email", ["asha.rao@medlify.in"])
    # their next email is about that application now
    gmail.messages = {"m2": (OUTREACH_FROM, "Interview for Senior ML Engineer",
                             "Can we schedule an interview call on Monday at 11?")}
    sorter = InboxSorter(lambda: Session(engine), lambda: gmail,
                         http=_two_llms(OUTREACH_REPLY, {"kind": "interview",
                                                         "evidence": "Can we schedule an interview call on Monday at 11?"}))
    asyncio.run(sorter.run_once())
    rows = owner_client.get("/api/inbox/signals").json()
    assert [(r["application_id"], r["kind"]) for r in rows] == [(app_id, "interview")]


def test_mail_read_before_this_version_is_checked_once(owner_client, session, engine, monkeypatch):
    monkeypatch.setattr(inbox.push, "notify", lambda *a, **k: None)
    session.add(MailSignal(gmail_id="m1", kind="other", state="ignored", sender=OUTREACH_FROM,
                           subject="Job Opportunity", outreach_checked=None))
    session.commit()
    gmail = FakeGmail({"m1": (OUTREACH_FROM, "Job Opportunity_Senior ML Engineer", OUTREACH_BODY)})
    sorter = InboxSorter(lambda: Session(engine), lambda: gmail, http=_two_llms(OUTREACH_REPLY))
    asyncio.run(sorter.run_once())
    rows = owner_client.get("/api/inbox/signals").json()
    assert [(r["kind"], r["company"]) for r in rows] == [("outreach", "Medlify")]
    assert owner_client.post(f"/api/inbox/signals/{rows[0]['id']}/ignore").status_code == 204
    assert owner_client.get("/api/inbox/signals").json() == []
    asyncio.run(sorter.run_once())  # checked once: not offered again
    assert owner_client.get("/api/inbox/signals").json() == []


def test_a_greeting_as_evidence_falls_back_to_a_subject_naming_the_role():
    subject = "Job Opportunity_Senior ML Engineer_ Medlify - Bangalore"
    body = "Dear Candidate, please find the details below. " + OUTREACH_BODY
    weak = {**OUTREACH_REPLY, "evidence": "Dear Candidate"}
    got = asyncio.run(inbox.classify_outreach(OUTREACH_FROM, subject, body, None, _llm(weak)))
    assert got == ("Medlify", "Senior ML Engineer", subject)
    # a subject that doesn't name the role is no evidence
    assert asyncio.run(inbox.classify_outreach(OUTREACH_FROM, "Hello", body, None, _llm(weak))) is False


THALES_SCREEN = ("Hi&nbsp;Sam Lee,Thanks for your interest in joining us as a&nbsp;Technical Lead(AI Engineer). In order "
                 "to get to know you better, we have a few questions.You’re invited to participate in our screening "
                 "process!\r\n   Submit by Dec 28, 2026\r\n" + "filler words here " * 200 +
                 "\r\n<td align=\"center\" style='margin:0px; background-color:\r\n  #353b46; border-radius: 10px\r\n  '>"
                 "<a style='display:inline-block;\r\n color:inherit' href=\"https://example.com/s\">Start</a></td>")


def test_html_after_a_plain_start_is_read_as_words():
    # Thales via a recruiting tool, live 2026-12-21: plain words first, HTML table tags after 3000 characters.
    from jobapp.portals.text import html_text
    text = html_text(THALES_SCREEN)
    assert "<td" not in text and "style=" not in text and "&nbsp;" not in text
    assert "Hi Sam Lee" in text and "Start" in text


def test_a_screening_invite_called_an_interview_is_a_test_to_do():
    # live 2026-12-21: the model said interview, quoting the invite; no interview cue, but it is a questionnaire.
    said = {"kind": "interview", "evidence": "We have a few questions.You’re invited to participate in our screening process!"}
    got = asyncio.run(classify("Thales Group <recruiting@jobalerts.thalesgroup.com>",
                               "Thales - Invites you to participate in our screening process", THALES_SCREEN, None, _llm(said)))
    assert got[0] == "assessment"


def test_two_roles_at_one_company_the_email_goes_to_the_role_it_names(make_application, session):
    from datetime import timedelta
    from jobapp.timeutil import now_utc
    ai = make_application(status="applied", title="Technical Lead(AI Engineer)", company="Thales",
                          updated_at=now_utc() - timedelta(minutes=3))
    ds = make_application(status="applied", title="Senior Technical Lead(Data Scientist)", company="Thales")
    apps = [ai, ds]
    got = match_application(apps, "Thales Group <thales@myworkday.com>",
                            "Thanks for your application - Technical Lead(AI Engineer) (R0351642)", "Dear Sam,")
    assert got.id == ai.id
    got = match_application(apps, "Thales Group <thales@myworkday.com>",
                            "Thanks for your application - Senior Technical Lead(Data Scientist) (R0351678)", "")
    assert got.id == ds.id
    assert match_application(apps, "Thales Group <x@thalesgroup.com>", "Your profile", "Hello").id == ds.id  # newest

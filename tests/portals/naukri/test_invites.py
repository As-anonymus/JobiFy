import pytest

from jobapp.portals.naukri.invites import classify

FORM_LINKS = [
    ([], "Please fill https://forms.gle/abc123 today", "form", "https://forms.gle/abc123", None),
    (["https://forms.gle/abc"], "Fill this", "form", "https://forms.gle/abc", None),
    (["https://docs.google.com/forms/d/e/1FAIpQ/viewform"], "Fill this", "form",
     "https://docs.google.com/forms/d/e/1FAIpQ/viewform", None),
    (["https://docs.google.com/document/d/1/edit"], "JD attached", "direct", None, None),
    (["https://docs.google.com/document/d/1/edit"], "share details to hr@x.com", "mail", None, "hr@x.com"),
    ([], "please share the following details to hr@x.com", "mail", None, "hr@x.com"),
    ([], "PLEASE   SHARE   THE   FOLLOWING   details TO HR@X.COM.", "mail", None, "HR@X.COM"),
    ([], "Kindly revert with your CV at jobs@corp.in", "mail", None, "jobs@corp.in"),
    ([], "You are invited to apply. Answer the questionnaire in the app.", "direct", None, None),
    ([], "Contact hr@x.com for any questions", "direct", None, None),
    ([], "Interested? Apply.\n--\nJane, Talent Team | jane@corp.in", "direct", None, None),
    ([], "Send details", "direct", None, None),  # request but no email
    ([], "", "direct", None, None),
    ([], "We will email you the details soon. Regards, jane@corp.in", "direct", None, None),
    ([], "Click to share your resume in the app. jane@corp.in", "direct", None, None),
    ([], "Please share details to a@x.com, b@y.com", "mail", None, "a@x.com"),
    ([], "Kindly share your current CTC, notice period to hr@acme.in", "mail", None, "hr@acme.in"),
    ([], "Kindly share the following details along with your updated resume: Current Location: Pune "
         "Best Regards, Name hr@example.com", "mail", None, "hr@example.com"),
    ([], "Please send the details below along with your CV. Regards, hr@example.com", "mail", None, "hr@example.com"),
    ([], "Kindly share the following details along with your updated resume: Current Location: Pune "
         "Best Regards, Name hr@example.com, other@example.com", "direct", None, None),
    ([], "Kindly share the following details. Regards HR@Example.com or hr@example.com", "mail", None, "HR@Example.com"),
    ([], "We will share the following details soon. hr@x.com", "direct", None, None),
    ([], "Kindly share the following details with the app. Regards", "direct", None, None),  # no address
    ([], "Interested candidates can revert with updated CV at jobs@acme.in", "mail", None, "jobs@acme.in"),
    ([], "Our team will send the details to you at jane@corp.in", "direct", None, None),
    (["https://forms.gle.evil.example/a"], "hello", "direct", None, None),
    (["https://docs.google.com.evil.example/forms/x"], "hello", "direct", None, None),
    (["https://forms.gle@evil.example/"], "hello", "direct", None, None),
    (["forms.gle/abc"], "hello", "direct", None, None),
    (["https://evil.example\\@forms.gle/x"], "hello", "direct", None, None),
    (["https://user:pw@forms.gle/x"], "hello", "direct", None, None),
    (["https://forms.gle/a\\b"], "hello", "direct", None, None),
]


@pytest.mark.parametrize("links,message,kind,form_url,reply_to", FORM_LINKS)
def test_kind_classification(links, message, kind, form_url, reply_to):
    assert classify(message, links) == (kind, form_url, reply_to)


def test_form_beats_mail():
    assert classify("share details to hr@x.com or https://forms.gle/z", [])[0] == "form"


# --- parse_invites over the scrubbed inbox fixture ---
import json
from datetime import datetime, timezone

from jobapp.portals.naukri.invites import parse_invites
from helpers import FIXTURES

NOW_ = datetime(2026, 12, 5, 6, 0, tzinfo=timezone.utc)


def inbox_fixture() -> dict:
    # The fixture scrubs addresses to the literal "<email>" (which strip_html would drop as a tag): give
    # it a real-looking address, as live data has. Ids and dates are the fixture's own.
    raw = (FIXTURES / "naukri" / "invites" / "inbox_list.json").read_text().replace("<email>", "hr@example.com")
    return json.loads(raw)["body"]


def test_parse_invites_fixture_fields():
    # The fixture has 5 items, 2 of them applied ([0] and [3], the "Kindly share cvs" one): 3 postings.
    posts = parse_invites(inbox_fixture(), NOW_)
    assert [p.portal_job_id for p in posts] == ["301126801744", "181126835597", "121126834239"]
    pro, form, profile = posts
    assert all(p.portal == "naukri" and p.url == "https://www.naukri.com/mnjuser/inbox" for p in posts)
    assert pro.title == "Junior Data Governance"
    assert pro.company == "Undisclosed company"  # no companyDetails / clientName
    assert pro.salary_text == "Not disclosed"  # hidesalary
    assert pro.invite.source == "pro" and pro.invite.kind == "mail" and pro.invite.reply_to == "hr@example.com"  # R6
    assert pro.invite.mail_id == "02" * 24 and pro.invite.message == pro.description
    assert (pro.exp_min, pro.exp_max) == (1, 4)
    assert pro.skills[:2] == ("Data Governance", "collibra")
    assert form.company == "Indium Software" and form.salary_text == "Not disclosed"
    assert form.invite.kind == "form" and form.invite.form_url == "https://forms.gle/EXAMPLEFORM"
    assert form.work_mode == "hybrid" and form.location_text == "Hyderabad, Bengaluru"
    assert profile.company == "Redington Group" and profile.title == "AI Solution Consultant"
    assert profile.invite.kind == "mail" and profile.invite.reply_to == "hr@example.com"
    assert profile.invite.source == "pro"
    assert profile.salary_text == "15.0 lacs - 30.0 lacs"  # shown salary text wins
    assert all("<" not in p.description for p in posts)


def test_parse_invites_kindly_share_cvs_is_mail():
    body = inbox_fixture()
    body["successResponse"]["inbox"][3]["isApplied"] = False  # the "Kindly share cvs to <email>" invite
    cv = next(p for p in parse_invites(body, NOW_) if p.portal_job_id == "171126818929")
    assert cv.invite.kind == "mail" and cv.invite.reply_to == "hr@example.com" and cv.invite.source == "nvite"
    assert cv.company == "Undisclosed company" and cv.salary_text == "16.0 lacs - 27.5 lacs"


def test_parse_invites_dates_and_robustness():
    body = inbox_fixture()
    items = body["successResponse"]["inbox"]
    items[2]["dateTime"] = "garbage"
    bad = [{"messageType": "recruiterMail", "jobDetails": {"jobTitle": 5}}, "not a dict",
           {**items[2], "messageType": "other"}]
    items[1:1] = bad
    posts = parse_invites(body, NOW_)
    assert len(posts) == 3
    by = {p.portal_job_id: p for p in posts}
    assert by["301126801744"].posted_at == datetime(2026, 12, 1, 3, 30, 4, tzinfo=timezone.utc)
    assert by["181126835597"].posted_at is None
    assert parse_invites({}, NOW_) == [] and parse_invites({"successResponse": {"inbox": None}}, NOW_) == []


def test_parse_invites_salary_fallback_and_links():
    body = inbox_fixture()
    items = body["successResponse"]["inbox"]
    misc = items[4]["jobDetails"]["miscJobDetails"]
    misc["salary"], misc["clientName"] = "", "Client Co"
    misc["jobDesc"] = '<p>Apply <a href="https://forms.gle/Z1">here</a></p>'
    items[4]["companyDetails"] = {"companyName": ""}
    del items[1]["jobDetails"]["jobCtc"]
    items[1]["jobDetails"]["miscJobDetails"]["hidesalary"] = False
    posts = {p.portal_job_id: p for p in parse_invites(body, NOW_)}
    redington, malaysia = posts["121126834239"], posts["301126801744"]
    assert redington.salary_text == "15-30 Lacs PA" and redington.company == "Client Co"
    assert redington.invite.kind == "form" and redington.invite.form_url == "https://forms.gle/Z1"
    assert malaysia.salary_text == "Not disclosed"  # no jobCtc


def test_pro_flag_accepts_string_one():
    body = inbox_fixture()
    for item in body["successResponse"]["inbox"]:
        item["powerNvite"] = "1"
    posts = parse_invites(body, NOW_)
    assert posts and all(p.invite.source == "pro" for p in posts)


def test_skip_reason_names_why_an_inbox_item_is_not_an_invite():
    from jobapp.portals.naukri.invites import skip_reason

    ok = {"messageType": "recruiterMail", "isApplied": False,
          "jobDetails": {"jobTitle": "Data Scientist", "applyUrlData": {"jobId": "031226025057"}}}
    assert skip_reason(ok) is None
    assert skip_reason({**ok, "isApplied": True}) == "applied"
    assert skip_reason({**ok, "messageType": "promoMail"}) == "type promoMail"
    assert skip_reason({**ok, "jobDetails": {"jobTitle": "DS", "applyUrlData": {}}}) == "no job id"
    assert skip_reason({**ok, "jobDetails": {"applyUrlData": {"jobId": "1"}}}) == "no title"

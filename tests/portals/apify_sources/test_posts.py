import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from jobapp.matching import ProfileSpec
from jobapp.portals.apify_sources.posts import LinkedInPostsSource, classify_post, extract_post

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "apify"
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def items() -> dict[str, dict]:
    data = json.loads((FIXTURES / "linkedin_posts.json").read_text())
    assert next(iter(data)) == "_note"
    return {i["id"]: i for i in data["items"]}


def post(pid: str):
    return extract_post(items()[pid], NOW, 3)


def test_classifier_drops_seekers_and_old_posts():
    for pid in ("p-seeker1", "p-seeker2", "p-old", "p-empty"):
        assert post(pid) is None
    assert classify_post("We're hiring a Data Engineer") is True
    assert classify_post("I am looking for a new role") is False


def test_post_with_email_is_mail_invite():
    p = post("p-mail")
    assert p.portal == "linkedin_posts" and p.found_via == "linkedin_post"
    assert p.invite.kind == "mail" and p.invite.reply_to == "careers@acme.example"
    assert p.invite.source == "linkedin_post" and p.invite.mail_id is None
    assert p.company == "ACME Corp" and p.external_url == p.url


def test_post_with_workday_link_is_direct():
    p = post("p-workday")
    wd = "https://globex.wd5.myworkdayjobs.com/en-US/External/job/Pune/Backend-Engineer_R7"
    assert p.invite.kind == "direct" and p.invite.form_url is None
    assert p.external_url == wd
    assert p.company == "Globex"


def test_post_with_form_link_is_form():
    p = post("p-form")
    assert p.invite.kind == "form" and p.invite.form_url == "https://forms.gle/abc123"
    assert p.external_url == "https://forms.gle/abc123"


def test_dm_post_points_to_post_url():
    p = post("p-dm")
    assert p.invite.kind == "form" and p.invite.form_url == p.url == p.external_url
    assert p.portal_job_id == "p-dm" and len(p.invite.message) <= 2000


def test_role_extraction():
    item = {"id": "x", "linkedinUrl": "https://www.linkedin.com/posts/x",
            "content": "We're hiring a Senior Data Engineer in Pune", "author": {}}
    p = extract_post(item, NOW, 3)
    assert "Senior Data Engineer" in p.title and len(p.title) <= 80 and p.company == ""


def test_input_rotates_keywords():
    src = LinkedInPostsSource(None, None)
    prof = ProfileSpec(id=1, name="p", keywords=["python", "spark"], locations=[])
    a, b = src.build_input(prof, 0), src.build_input(prof, 1)
    assert a["searchQueries"] == ["python hiring india"] and b["searchQueries"] == ["spark hiring india"]
    assert a["sortBy"] == "date" and a["postedLimit"] == "24h" and a["maxPosts"] == 20


def test_to_postings_filters():
    out = LinkedInPostsSource(None, None, clock=lambda: NOW).to_postings(list(items().values()))
    assert {p.portal_job_id for p in out} == {"p-mail", "p-workday", "p-form", "p-dm", "p-iamhiring",
                                              "p-imhiring", "p-hiringnow", "p-prefix"}


def test_seeker_patterns_drop_job_seeker_posts():
    for pid in ("p-seeker3", "p-seeker4", "p-seeker5"):
        assert post(pid) is None, pid
    assert classify_post("Looking for a role in Pune. Anyone hiring for a developer?") is False
    assert classify_post("Actively looking, hiring managers please reach out. Hiring for a role?") is False


def test_open_to_work_needs_word_boundaries():
    assert classify_post("We are hiring a Data Engineer. Our culture is not about being an open to workplace.") is True
    assert classify_post("hiring for a dev. Reopen to workflows") is True
    assert classify_post("hiring for a dev. open to work") is False


def test_i_am_hiring_variants_are_strong_hiring_signals():
    for pid in ("p-iamhiring", "p-imhiring", "p-hiringnow"):
        p = post(pid)  # seeker phrases in these posts do not drop them
        assert p is not None, pid
    assert classify_post("I\u2019m hiring. Open to work chats welcome") is True
    assert classify_post("Open to work. #hiringnow") is True


def test_input_adds_profile_place():
    src = LinkedInPostsSource(None, None)
    prof = ProfileSpec(id=1, name="p", keywords=["python"], locations=["pune", "bangalore"])
    assert src.build_input(prof, 1)["searchQueries"] == ["python hiring bangalore"]


def _mk(text: str):
    return extract_post({"id": "x", "linkedinUrl": "https://www.linkedin.com/posts/x", "content": text,
                         "author": {}}, NOW, 3)


@pytest.mark.parametrize("text,title", [
    ("#urgent #hiring\n\nRole: DATA SCIENTIST LEAD (12+ years)\nLocation: Pune", "DATA SCIENTIST LEAD"),
    ("🚨 URGENT HIRING – ML Ops Lead Engineer 🚨\n\nJob Title: ML Ops Lead Engineer\nLocation: Pune",
     "ML Ops Lead Engineer"),
    ("🍔 Hiring: Data Scientist (GCP) | Pune\nWe’re looking for a Data Scientist", "Data Scientist"),
    ("#hiring Cheminformatics Data Scientist - AI Trainer\nApply here: https://example.com/a",
     "Cheminformatics Data Scientist"),
    ("Our team is hiring across Technology, Data and Risk.\nPosition: Senior Analyst", "Senior Analyst"),
])
def test_role_prefers_labels_and_headlines(text, title):
    assert _mk(text).title == title


def test_location_line_sets_location_text():
    p = _mk("We are hiring\nRole: Data Scientist\nLocation: Dallas TX (Day 1 onsite)")
    assert p.location_text.startswith("Dallas TX")


@pytest.mark.parametrize("text", [
    "🚀 Our Latest IT Consultant Hotlist – Available for New Opportunities! We are hiring partners",
    "#hiring Data Engineer\nEmployment: W2 / C2C",
    "***US Requirement***\nWe are hiring a Data Scientist",
])
def test_hotlists_and_us_staffing_are_not_openings(text):
    assert classify_post(text) is False

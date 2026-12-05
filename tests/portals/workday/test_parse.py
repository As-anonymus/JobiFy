import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from jobapp.models import WorkdayCompany
from jobapp.portals.workday.parse import parse_detail, parse_jobs, parse_posted_on

FIX = Path(__file__).parents[2] / "fixtures" / "workday"
NOW = datetime(2026, 12, 5, 6, 0, tzinfo=timezone.utc)


def _body(name):
    return json.loads((FIX / name).read_text())["body"]


def _company():
    return WorkdayCompany(id=1, name="Deutsche Bank", careers_url="https://db.wd3.myworkdayjobs.com/DBWebSite",
                          host="db.wd3.myworkdayjobs.com", tenant="db", site="DBWebSite")


def test_parse_jobs_fields():
    body = _body("jobs_search.json")
    postings = parse_jobs(_company(), body, NOW)
    assert len(postings) == len(body["jobPostings"])
    first = postings[0]
    raw = body["jobPostings"][0]
    assert first.portal == "workday"
    assert first.portal_job_id == "db:R0390098"
    assert first.company == "Deutsche Bank"
    assert first.url == "https://db.wd3.myworkdayjobs.com/en-US/DBWebSite" + raw["externalPath"]
    assert first.location_text == raw["locationsText"]
    assert first.posted_at == NOW - timedelta(days=30)


def test_parse_jobs_missing_optional_fields_and_req_fallback():
    body = {"jobPostings": [{"title": "T", "externalPath": "/job/x/Some-Title_R99-1", "bulletFields": ["Remote"]}]}
    (p,) = parse_jobs(_company(), body, NOW)
    assert p.portal_job_id == "db:Some-Title_R99-1"
    assert p.location_text == "" and p.posted_at is None


def test_parse_posted_on_variants():
    assert parse_posted_on("Posted Today", NOW) == NOW
    assert parse_posted_on("Posted Yesterday", NOW) == NOW - timedelta(days=1)
    assert parse_posted_on("Posted 5 Days Ago", NOW) == NOW - timedelta(days=5)
    assert parse_posted_on("Posted 30+ Days Ago", NOW) == NOW - timedelta(days=30)
    assert parse_posted_on("Sometime", NOW) is None
    assert parse_posted_on("", NOW) is None


def test_parse_detail_strips_html():
    body = _body("job_detail.json")
    d = parse_detail(body)
    assert d.external_url is None and d.complete is True
    assert d.description and "<" not in d.description and "&nbsp;" not in d.description

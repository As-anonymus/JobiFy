from datetime import datetime, timezone

from helpers import load
from jobapp.portals.base import external_kind
from jobapp.portals.naukri.parse import parse_job_detail, parse_search_response


def test_parse_complete_item():
    postings, skipped = parse_search_response(load("search_sample.json"))
    p = postings[0]
    assert (p.portal, p.title, p.company, p.work_mode, p.exp_min, p.exp_max) == ("naukri", "Data Scientist", "Acme Health", "hybrid", 3, 5)
    assert p.skills == ("Python", "Machine Learning", "Azure")
    assert p.posted_at == datetime.fromtimestamp(1796300000, tz=timezone.utc)
    assert p.url.startswith("https://www.naukri.com/")
    assert p.location_text == "Hybrid - Pune" and p.salary_text == "10-15 Lacs PA"
    assert "hr@acmehealth.in" in p.description and "<p>" not in p.description


def test_malformed_items_are_skipped():
    postings, skipped = parse_search_response(load("search_sample.json"))
    assert len(postings) == 2 and skipped == 2


def test_remote_mode():
    assert parse_search_response(load("search_sample.json"))[0][1].work_mode == "remote"


def test_detail_external_workday():
    d = parse_job_detail(load("detail_sample.json"))
    assert external_kind(d.external_url) == "workday"
    assert d.emails == ("careers@acme.in",)


def test_external_kind_other_and_none():
    assert external_kind("https://careers.acme.com/apply") == "other" and external_kind(None) is None

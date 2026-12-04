from datetime import datetime, timezone

import pytest
from helpers import load
from jobapp.portals.base import JobDetail, external_kind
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


def _item(**kw):
    base = {"jobId": "1", "title": "T", "companyName": "C", "jdURL": "/j-1", "createdDate": 1796300000000}
    return {**base, **kw}


def test_bad_created_date_skips_item_only():
    for bad in ("abc", 10**30, [1], -10**18):
        postings, skipped = parse_search_response({"jobDetails": [_item(createdDate=bad), _item(jobId="2")]})
        assert [p.portal_job_id for p in postings] == ["2"] and skipped == 1


def test_non_string_url_skips_item_only():
    postings, skipped = parse_search_response({"jobDetails": [_item(jdURL=123), _item(jobId="2")]})
    assert [p.portal_job_id for p in postings] == ["2"] and skipped == 1


def test_detail_unexpected_shape():
    for bad in ([], "x", None):
        d = parse_job_detail({"jobDetails": bad})
        assert d == JobDetail(description="")


def test_external_kind_exact_workday_host():
    assert external_kind("https://evilmyworkdayjobs.com/x") == "other"
    assert external_kind("https://myworkdayjobs.com/x") == "workday"


@pytest.mark.parametrize("bad", [
    {"placeholders": ["Pune", "3-5 Yrs"]},
    {"placeholders": {"type": "location", "label": "Pune"}},
    {"tagsAndSkills": ["Python", "ML"]},
    {"jobDescription": ["<p>x</p>"]},
    {"title": ["Data", "Scientist"]},
    {"title": {"text": "Data Scientist"}},
    {"companyName": {"name": "Acme"}},
    {"jobId": {"id": 1}},
    {"title": True},
])
def test_malformed_field_skips_item_only(bad):
    postings, skipped = parse_search_response({"jobDetails": [{**_item(), **bad}, _item(jobId="2")]})
    assert [p.portal_job_id for p in postings] == ["2"] and skipped == 1


def test_int_id_title_company_are_stringified():
    postings, skipped = parse_search_response({"jobDetails": [_item(jobId=7, title=2026, companyName=3)]})
    assert skipped == 0
    p = postings[0]
    assert (p.portal_job_id, p.title, p.company) == ("7", "2026", "3")


@pytest.mark.parametrize("detail, expected", [
    ({"description": ["<p>a@b.in</p>"]}, JobDetail(description="")),
    ({"description": {"html": "x"}}, JobDetail(description="")),
    ({"description": "<p>hi</p>", "applyRedirectUrl": {"url": "https://x.myworkdayjobs.com/a"}},
     JobDetail(description="hi")),
    ({"description": "<p>hi</p>", "applyRedirectUrl": ["https://x.com"]}, JobDetail(description="hi")),
])
def test_detail_malformed_fields_ignored(detail, expected):
    d = parse_job_detail({"jobDetails": detail})
    assert d == expected
    assert external_kind(d.external_url) is None

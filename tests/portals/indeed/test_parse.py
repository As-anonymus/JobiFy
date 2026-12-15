from datetime import datetime, timezone

from jobapp.portals.indeed.parse import parse_search, search_url
from helpers import FIXTURES

PAGE = (FIXTURES / "indeed" / "search_page.html").read_text()


def test_search_page_jobs_become_postings():
    jobs = parse_search(PAGE)
    assert [j.portal_job_id for j in jobs] == ["3b387f066930f6af", "ecac1e1611cd9516", "71b79911d1eba08c"]
    j = jobs[0]
    assert (j.portal, j.title, j.company, j.location_text) == (
        "indeed", "AI Generalist", "TechnoBridge Systems Pvt Ltd", "Hinjewadi, Pune, Maharashtra")
    assert j.url == "https://in.indeed.com/viewjob?jk=3b387f066930f6af"
    assert j.posted_at == datetime.fromtimestamp(1797228000, tz=timezone.utc)
    assert j.found_via == "search" and "<" not in j.description and j.description


def test_a_page_without_job_data_has_no_postings():
    assert parse_search("<html><title>Blocked - Indeed.com</title></html>") == []


def test_expired_jobs_are_left_out():
    assert parse_search(PAGE.replace('"expired": false', '"expired": true', 1))[0].portal_job_id != "3b387f066930f6af"


def test_search_url_for_a_keyword_and_location():
    assert search_url("data scientist", "Pune", 3) == "https://in.indeed.com/jobs?q=data+scientist&l=Pune&fromage=3&sort=date"
    assert search_url("ml engineer", "", 1) == "https://in.indeed.com/jobs?q=ml+engineer&fromage=1&sort=date"

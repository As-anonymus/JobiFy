import json

from jobapp.portals.instahyre.parse import (
    APPLY_MARKER, detail_path, feed_path, job_id_from_url, parse_feed, with_detail)
from helpers import FIXTURES

FEED = json.loads((FIXTURES / "instahyre" / "feed_page.json").read_text())
DETAIL = json.loads((FIXTURES / "instahyre" / "job_detail.json").read_text())


def test_feed_jobs_become_postings():
    jobs, nxt = parse_feed(FEED)
    assert [j.portal_job_id for j in jobs] == ["446552", "442770", "446122"]  # the closed role is left out
    j = jobs[0]
    assert (j.portal, j.title, j.company, j.location_text) == ("instahyre", "AI Engineer", "Anarock", "Bangalore")
    assert j.url == "https://www.instahyre.com/job-446552-ai-engineer-at-anarock-bangalore/"
    assert "RAG" in j.skills and j.found_via == "reco_profile" and j.posted_at is None
    assert nxt == FEED["meta"]["next"]


def test_the_last_page_has_no_next_and_a_bad_body_has_no_jobs():
    assert parse_feed({**FEED, "meta": {**FEED["meta"], "next": None}})[1] is None
    assert parse_feed({}) == ([], None)
    assert parse_feed({"objects": "x"}) == ([], None)


def test_the_detail_adds_text_and_the_experience_range():
    job = next(j for j in parse_feed(FEED)[0] if j.portal_job_id == "442770")
    full = with_detail(job, DETAIL)
    assert (full.exp_min, full.exp_max) == (2, 5)
    assert "<" not in full.description and "Data Scientist" in full.description
    assert full.title == job.title and full.url == job.url


def test_paths_and_ids():
    assert feed_path(20) == ("/api/v1/candidate_opportunities/candidate_matching?companies=&company_size="
                             "&industry_type=&interest_facet=0&job_categories=&job_functions=&job_type="
                             "&location=&limit=10&offset=20")
    assert detail_path("442770") == "/api/v1/employer_public_jobs/442770"
    assert job_id_from_url("https://www.instahyre.com/job-442770-data-scientist-at-zoomcar-bangalore/") == "442770"
    assert job_id_from_url("https://www.instahyre.com/candidate/opportunities/") is None
    assert APPLY_MARKER == "/candidate_matching/apply"

import pytest

from jobapp.portals.workday.urls import WorkdaySite, parse_careers_url

EXPECTED = WorkdaySite("db.wd3.myworkdayjobs.com", "db", "DBWebSite")


@pytest.mark.parametrize("url", [
    "https://db.wd3.myworkdayjobs.com/en-US/DBWebSite",
    "https://db.wd3.myworkdayjobs.com/DBWebSite/job/Pune/X_R1",
])
def test_parse_careers_url_variants(url):
    site = parse_careers_url(url)
    assert site == EXPECTED
    assert site.base_url == "https://db.wd3.myworkdayjobs.com"
    assert site.jobs_api == "https://db.wd3.myworkdayjobs.com/wday/cxs/db/DBWebSite/jobs"


@pytest.mark.parametrize("url", ["https://example.com/jobs", "not a url", "https://db.wd3.myworkdayjobs.com/"])
def test_parse_rejects_non_workday(url):
    with pytest.raises(ValueError, match="Not a Workday careers URL"):
        parse_careers_url(url)

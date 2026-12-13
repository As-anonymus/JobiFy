from datetime import datetime, timezone

from jobapp.ingest import already_stored, select_new_matches, store_match
from jobapp.matching import ProfileSpec
from jobapp.portals.base import JobDetail, JobPosting

NOW = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)
GH = "https://job-boards.greenhouse.io/capco/jobs/123"
SPEC = ProfileSpec(id=1, name="p", keywords=("data",))


def posting(portal, pid, company, url):
    return JobPosting(portal=portal, portal_job_id=pid, title="Data Engineer", company=company, url=url,
                      posted_at=NOW, description="data python", external_url=url if portal == "greenhouse" else None)


def store(session, p, ext):
    [(c, *_)] = select_new_matches(session, [p], [SPEC], NOW)[:1] or [(None,)]
    return store_match(session, c, JobDetail(description="data python", external_url=ext), NOW)


def test_a_board_job_already_stored_from_a_naukri_hand_off_is_not_stored_again(session):
    store(session, posting("naukri", "N1", "Capco Technologies Pvt Ltd", "https://naukri.com/1"), GH)
    again = posting("greenhouse", "capco:123", "Capco", GH)
    assert already_stored(session, again, JobDetail(description="x", external_url=GH), NOW)


def test_a_naukri_hand_off_to_a_stored_board_job_is_not_stored_again(session):
    store(session, posting("greenhouse", "capco:123", "Capco", GH), GH)
    n = posting("naukri", "N2", "Capco Technologies Pvt Ltd", "https://naukri.com/2")
    assert already_stored(session, n, JobDetail(description="x", external_url="https://boards.greenhouse.io/capco/jobs/123?gh_src=n"), NOW)
    other = JobDetail(description="x", external_url="https://job-boards.greenhouse.io/capco/jobs/999")
    assert already_stored(session, n, other, NOW) is None

import pytest
from sqlalchemy.orm import Session

from jobapp import workday_accounts as wa
from jobapp.models import Application, Job, WorkdayCompany

HOST = "acme.wd5.myworkdayjobs.com"
URL = f"https://{HOST}/en-US/Jobs/job/Pune/Data-Scientist_R1"
REFUSED = "Workday sign-in failed for Acme: You may have entered the wrong email address or password"


def add(session, profile, n, status, error="", *, url=URL, portal="workday", external_url=None):
    job = Job(portal=portal, portal_job_id=str(n), title=f"Job {n}", company="Acme", url=url, external_url=external_url,
              dedupe_key=str(n))
    app = Application(job=job, profile_id=profile.id, score=90, matched_keywords=[], status=status, last_error=error)
    session.add(app)
    session.commit()
    return app


@pytest.fixture
def company(session):
    c = WorkdayCompany(name="Acme", careers_url=f"https://{HOST}/Jobs", host=HOST, tenant="acme", site="Jobs")
    session.add(c)
    session.commit()
    return c


def test_state_is_kept_per_company(session):
    assert wa.state(session, "acme") is None
    wa.note(session, "acme", wa.REFUSED)
    session.commit()
    assert wa.state(session, "acme") == wa.REFUSED and wa.state(session, "other") is None
    wa.note(session, "acme", wa.OK)
    assert wa.state(session, "acme") == wa.OK


def test_only_jobs_that_failed_at_the_sign_in_go_back_to_review(session, profile_row):
    skipped = add(session, profile_row, 1, "skipped", REFUSED)
    handed = add(session, profile_row, 2, "needs_answer", REFUSED, url="https://in.linkedin.com/jobs/view/2",
                 portal="linkedin", external_url=URL)
    unfinished = add(session, profile_row, 3, "failed", "Workday account creation did not finish for Acme")
    own_skip = add(session, profile_row, 4, "skipped")
    sent = add(session, profile_row, 5, "applied", REFUSED)
    submitted = add(session, profile_row, 6, "failed", "Submitted, but no confirmation was seen")
    other = add(session, profile_row, 7, "skipped", REFUSED, url=URL.replace("acme.", "notacme."))
    assert len(wa.waiting(session, HOST)) == 3
    assert wa.back_to_review(session, HOST) == 3
    assert [a.status for a in (skipped, handed, unfinished)] == ["matched"] * 3 and skipped.last_error == ""
    assert [a.status for a in (own_skip, sent, submitted, other)] == ["skipped", "applied", "failed", "skipped"]
    assert wa.back_to_review(session, HOST) == 0


def test_older_failures_are_read_once_at_the_first_start(session, profile_row):
    add(session, profile_row, 1, "skipped", REFUSED)
    add(session, profile_row, 2, "skipped", "Workday account creation did not finish for Beta",
        url=URL.replace("acme.", "beta."))
    add(session, profile_row, 3, "skipped", REFUSED, url=URL.replace("acme.", "gamma."))
    add(session, profile_row, 4, "applied", url=URL.replace("acme.", "gamma."))  # signed in since
    wa.seed(session)
    assert (wa.state(session, "acme"), wa.state(session, "beta"), wa.state(session, "gamma")) == \
        (wa.REFUSED, wa.UNCONFIRMED, None)
    wa.note(session, "acme", wa.OK)
    session.commit()
    wa.seed(session)
    assert wa.state(session, "acme") == wa.OK

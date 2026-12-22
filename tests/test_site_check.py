from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from jobapp import effort, site_check
from jobapp.models import Application, AppSettings, SiteCheck
from jobapp.timeutil import now_utc


async def _nap(_):
    pass


def _checker(session, reply):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return reply(request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True)
    return site_check.SiteChecker(lambda: Session(session.get_bind()), http=http, sleep=_nap), calls


def _job(make_job, n=1, **job):
    values = {"portal": "careers", "portal_job_id": f"C{n}", "external_kind": "other",
              "external_url": f"https://jobs{n}.example.com/{n}"}
    app = Application(job=make_job(**{**values, **job}), status="matched", score=80)
    session = object_session(app.job)
    session.add(app)
    session.commit()
    return app


def html(body, status=200):
    page = f"<html><head><script>var t='This job has expired'</script></head><body>{body}</body></html>"
    return lambda r: httpx.Response(status, html=page)


def _age(session, days):
    session.query(SiteCheck).update({"checked_at": now_utc() - timedelta(days=days)})
    session.commit()


@pytest.mark.asyncio
async def test_a_page_that_says_closed_is_skipped_with_the_reason(session, make_job):
    app = _job(make_job)
    checker, _ = _checker(session, html("<h1>Data Scientist</h1><p>This job is no longer available.</p>"))
    assert (await checker.run_once())["closed"] == 1
    session.expire_all()
    app = session.get(Application, app.id)
    assert app.status == "skipped" and app.last_error.startswith("Job closed")
    assert app.events[-1].source == "site check"


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [
    "<h1>Data Scientist</h1><a>Apply now</a><footer>Applications are closed for interns</footer>",
    "<div id='root'></div>"])
async def test_an_open_or_unreadable_page_stays(session, make_job, body):
    app = _job(make_job)
    checker, _ = _checker(session, html(body))
    assert (await checker.run_once())["closed"] == 0
    session.expire_all()
    assert session.get(Application, app.id).status == "matched"


@pytest.mark.asyncio
async def test_a_missing_page_counts_only_when_seen_twice_a_day_apart(session, make_job):
    app = _job(make_job)
    checker, calls = _checker(session, html("Not found", 404))
    assert (await checker.run_once())["closed"] == 0
    assert await checker.run_once() is None  # not asked again yet
    _age(session, 2)
    assert (await checker.run_once())["closed"] == 1 and len(calls) == 2
    session.expire_all()
    assert session.get(Application, app.id).status == "skipped"


@pytest.mark.asyncio
async def test_a_refusal_or_a_broken_site_never_closes_a_job(session, make_job):
    app = _job(make_job)
    for status in (403, 429, 500):
        checker, calls = _checker(session, html("This job has expired", status))
        await checker.run_once()
        assert len(calls) == 1
        _age(session, 9)
    session.expire_all()
    assert session.get(Application, app.id).status == "matched"


@pytest.mark.asyncio
async def test_job_portals_private_addresses_and_a_paused_app_are_left_alone(session, make_job):
    urls = ["https://www.linkedin.com/jobs/view/1", "https://in.indeed.com/viewjob?jk=1",
            "https://x.wd3.myworkdayjobs.com/a/job/1", "http://127.0.0.1:8000/x", "http://192.168.1.4/x",
            "https://chat.whatsapp.com/abc", "http://localhost/x"]
    for n, url in enumerate(urls, 1):
        _job(make_job, n, external_url=url)
    checker, calls = _checker(session, html("This job has expired"))
    assert await checker.run_once() is None and calls == []
    _job(make_job, 20)
    session.get(AppSettings, 1).paused = True
    session.commit()
    assert await checker.run_once() is None and calls == []


@pytest.mark.asyncio
async def test_a_redirect_to_a_private_address_is_not_followed(session, make_job):
    _job(make_job)
    checker, calls = _checker(session, lambda r: httpx.Response(302, headers={"location": "http://127.0.0.1/x"}))
    assert (await checker.run_once())["closed"] == 0
    assert calls == ["https://jobs1.example.com/1"]


@pytest.mark.asyncio
async def test_a_job_put_back_by_the_owner_is_not_closed_again(session, make_job):
    app = _job(make_job)
    checker, _ = _checker(session, html("This job has expired"))
    await checker.run_once()
    session.expire_all()
    session.get(Application, app.id).status = "matched"
    _age(session, 9)
    assert await checker.run_once() is None


@pytest.mark.parametrize("job,want", [
    (dict(portal="naukri", external_kind=None, external_url=None), "app"),
    (dict(portal="careers", external_kind="workday", external_url="https://x.wd3.myworkdayjobs.com/a/job/1"), "app"),
    (dict(portal="linkedin", external_url="https://www.linkedin.com/jobs/view/1"), "app"),
    (dict(portal="careers", external_url="https://jobs.lever.co/acme/1"), "form"),
    (dict(portal="careers", external_url="https://eofe.fa.us2.oraclecloud.com/hcmUI/1"), "account"),
    (dict(portal="naukri", external_url="https://uhg.taleo.net/x"), "account"),
    (dict(portal="linkedin_posts", external_url="https://chat.whatsapp.com/x"), "hand"),
    (dict(portal="linkedin_posts", external_url="https://www.linkedin.com/posts/x"), "hand"),
    (dict(portal="naukri", external_kind=None, external_url=None, invite_kind="mail"), "hand"),
])
def test_effort(make_job, job, want):
    values = {"portal_job_id": "X", "external_kind": "other", **job}
    assert effort.of(Application(job=make_job(**values), status="matched")) == want


def test_review_cards_carry_the_effort(owner_client, make_job):
    _job(make_job, external_url="https://jobs.lever.co/acme/1")
    assert owner_client.get("/api/review").json()["ready"][0]["effort"] == "form"

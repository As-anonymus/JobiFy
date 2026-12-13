import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from jobapp.matching import ProfileSpec
from jobapp.models import GreenhouseCompany
from jobapp.portals.base import PortalError
from jobapp.portals.greenhouse.adapter import BOARD_INTERVAL, GreenhouseAdapter

NOW = datetime(2026, 12, 13, 6, 0, tzinfo=timezone.utc)
BOARD = json.loads((Path(__file__).parents[2] / "fixtures/greenhouse/board_jobs.json").read_text())
PROFILE = ProfileSpec(id=1, name="p", keywords=("data",))


async def no_sleep(_s):
    return None


def make(engine, handler, now=NOW):
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return GreenhouseAdapter(lambda: Session(engine), http=http, now=lambda: now, sleep=no_sleep)


def add_board(engine, token="globex", **kw):
    with Session(engine) as s:
        s.add(GreenhouseCompany(name=kw.pop("name", "Globex"), token=token, **kw))
        s.commit()


async def test_discover_maps_board_jobs_to_postings(engine):
    add_board(engine)
    seen = []

    def handler(req):
        seen.append(str(req.url))
        return httpx.Response(200, json=BOARD)

    postings = {p.portal_job_id: p for p in await make(engine, handler).discover(PROFILE)}
    assert seen == ["https://boards-api.greenhouse.io/v1/boards/globex/jobs?content=true"]
    ds = postings["globex:8419107"]
    assert (ds.portal, ds.title, ds.company, ds.location_text) == ("greenhouse", "Senior Data Scientist", "Globex", "Bengaluru, India")
    assert ds.url == "https://job-boards.greenhouse.io/globex/jobs/8419107"
    assert ds.external_url == "https://job-boards.greenhouse.io/globex/jobs/8419107"
    assert ds.posted_at == datetime(2026, 12, 11, 14, 30, tzinfo=timezone.utc)  # first_published wins
    assert ds.description == "Build ML models in Python."
    ae = postings["globex:555"]
    assert ae.posted_at == datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc)  # falls back to updated_at
    # a company page link is replaced by the Greenhouse job page the robot can fill
    assert ae.url == ae.external_url == "https://job-boards.greenhouse.io/globex/jobs/555"
    with Session(engine) as s:
        b = s.scalars(select(GreenhouseCompany)).one()
        assert b.last_scan_at is not None and b.next_scan_at == NOW + BOARD_INTERVAL and b.fail_streak == 0


async def test_details_are_inline(engine):
    add_board(engine)
    ad = make(engine, lambda req: httpx.Response(200, json=BOARD))
    [p, *_] = await ad.discover(PROFILE)
    assert ad.details_inline
    d = await ad.fetch_details(p)
    assert d.external_url == p.external_url and d.description == p.description and d.complete


async def test_a_board_scanned_recently_is_not_fetched_again_but_its_jobs_are_returned(engine):
    add_board(engine)
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(200, json=BOARD)

    ad = make(engine, handler)
    first = await ad.discover(PROFILE)
    second = await ad.discover(ProfileSpec(id=2, name="q"))
    assert len(calls) == 1 and len(second) == len(first) == 2


async def test_a_404_disables_the_board(engine):
    add_board(engine, token="gone")
    add_board(engine, token="globex")

    def handler(req):
        return httpx.Response(404) if "/gone/" in str(req.url) else httpx.Response(200, json=BOARD)

    postings = await make(engine, handler).discover(PROFILE)
    assert len(postings) == 2
    with Session(engine) as s:
        gone = s.scalars(select(GreenhouseCompany).where(GreenhouseCompany.token == "gone")).one()
        assert not gone.enabled and gone.last_error == "Not a Greenhouse board"


async def test_a_server_error_backs_off_that_board_only(engine):
    add_board(engine, token="flaky")
    add_board(engine, token="globex")

    def handler(req):
        return httpx.Response(503) if "/flaky/" in str(req.url) else httpx.Response(200, json=BOARD)

    assert len(await make(engine, handler).discover(PROFILE)) == 2
    with Session(engine) as s:
        f = s.scalars(select(GreenhouseCompany).where(GreenhouseCompany.token == "flaky")).one()
        assert f.enabled and f.fail_streak == 1 and f.last_error == "HTTP 503"
        assert f.next_scan_at == NOW + timedelta(minutes=30)


async def test_every_board_failing_is_a_portal_error(engine):
    add_board(engine)
    with pytest.raises(PortalError):
        await make(engine, lambda req: httpx.Response(500)).discover(PROFILE)


async def test_eu_boards_are_listed_by_the_one_public_api(engine):
    add_board(engine, token="nice", api_host="boards-api.eu.greenhouse.io")
    seen = []

    def handler(req):
        seen.append(req.url.host)
        return httpx.Response(200, json={"jobs": []})

    await make(engine, handler).discover(PROFILE)
    assert seen == ["boards-api.greenhouse.io"]


async def test_review_jobs_gone_from_a_fetched_board_are_closed(engine, session, make_job):
    from jobapp.models import Application, ApplicationEvent
    from jobapp.portals.closed import CLOSED_REASON

    add_board(engine)
    gh = "https://job-boards.greenhouse.io/globex/jobs/"

    def app(job, status):
        job.first_seen_at = NOW - timedelta(days=1)  # stored before this scan's fetch
        a = Application(job_id=job.id, status=status)
        session.add(a)
        session.flush()
        return a

    gone = app(make_job(portal="greenhouse", portal_job_id="globex:999", url=gh + "999"), "matched")
    still = app(make_job(portal="greenhouse", portal_job_id="globex:8419107", url=gh + "8419107"), "matched")
    applied = app(make_job(portal="greenhouse", portal_job_id="globex:777", url=gh + "777"), "applied")
    handed = app(make_job(portal="linkedin", url="https://www.linkedin.com/jobs/view/1",
                          external_url=gh + "998", external_kind="greenhouse"), "queued")
    other = app(make_job(portal="greenhouse", portal_job_id="initech:5", url="https://job-boards.greenhouse.io/initech/jobs/5"), "matched")
    session.commit()

    adapter = make(engine, lambda req: httpx.Response(200, json=BOARD))
    await adapter.discover(PROFILE)
    assert await adapter.sweep_closed(session, NOW) == 2
    session.expire_all()
    assert (gone.status, gone.last_error) == ("skipped", CLOSED_REASON)
    assert handed.status == "skipped"
    assert (still.status, applied.status, other.status) == ("matched", "applied", "matched")
    kinds = session.scalars(select(ApplicationEvent.kind).where(ApplicationEvent.application_id == gone.id)).all()
    assert kinds == ["skipped"]
    assert await adapter.sweep_closed(session, NOW) == 0  # only boards fetched since the last sweep


async def test_a_failed_board_closes_nothing(engine, session, make_job):
    from jobapp.models import Application

    add_board(engine)
    job = make_job(portal="greenhouse", portal_job_id="globex:999", url="https://job-boards.greenhouse.io/globex/jobs/999")
    a = Application(job_id=job.id, status="matched")
    session.add(a)
    session.commit()
    adapter = make(engine, lambda req: httpx.Response(500))
    with pytest.raises(PortalError):
        await adapter.discover(PROFILE)
    assert await adapter.sweep_closed(session, NOW) == 0 and a.status == "matched"


def _review_job(session, make_job, job_id="999"):
    from jobapp.models import Application

    j = make_job(portal="greenhouse", portal_job_id=f"globex:{job_id}",
                 url=f"https://job-boards.greenhouse.io/globex/jobs/{job_id}")
    j.first_seen_at = NOW - timedelta(days=1)
    a = Application(job_id=j.id, status="matched")
    session.add(a)
    session.commit()
    return a


async def test_an_empty_board_list_closes_nothing(engine, session, make_job):
    add_board(engine)
    a = _review_job(session, make_job)
    adapter = make(engine, lambda req: httpx.Response(200, json={"jobs": []}))
    await adapter.discover(PROFILE)
    assert await adapter.sweep_closed(session, NOW) == 0 and a.status == "matched"


async def test_a_listed_job_with_no_title_is_not_closed(engine, session, make_job):
    add_board(engine)
    a = _review_job(session, make_job, "4242")
    body = {"jobs": [*BOARD["jobs"], {"id": 4242, "title": ""}]}
    adapter = make(engine, lambda req: httpx.Response(200, json=body))
    await adapter.discover(PROFILE)
    assert await adapter.sweep_closed(session, NOW) == 0 and a.status == "matched"


async def test_an_old_fetch_is_not_swept_by_a_later_scan(engine, session, make_job):
    add_board(engine)
    adapter = make(engine, lambda req: httpx.Response(200, json=BOARD))
    await adapter.discover(PROFILE)  # fetched, but this scan never reached its sweep
    a = _review_job(session, make_job)
    # the next scan starts an hour later; its board is not due, so nothing is fetched in it
    assert await adapter.sweep_closed(session, NOW + timedelta(hours=1)) == 0 and a.status == "matched"


async def test_a_job_stored_after_the_fetch_is_not_closed(engine, session, make_job):
    add_board(engine)
    adapter = make(engine, lambda req: httpx.Response(200, json=BOARD))
    await adapter.discover(PROFILE)
    a = _review_job(session, make_job)
    a.job.first_seen_at = NOW + timedelta(minutes=1)
    session.commit()
    assert await adapter.sweep_closed(session, NOW) == 0 and a.status == "matched"

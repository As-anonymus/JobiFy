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

import pytest

from jobapp.portals.base import PortalError, PortalNeedsLogin
from jobapp.portals.naukri.adapter import NaukriAdapter
from helpers import FakeBrowser, fake_capture, load, no_sleep, posting, spec

OK_URL = "https://www.naukri.com/x"


async def test_login_wall_raises_needs_login(monkeypatch):
    a = NaukriAdapter(FakeBrowser())
    monkeypatch.setattr(a, "_capture_json", fake_capture(status=200, data=None, final_url="https://www.naukri.com/nlogin/login"))
    with pytest.raises(PortalNeedsLogin):
        await a.discover(spec())


@pytest.mark.parametrize("status", [401, 403])
async def test_auth_status_raises_needs_login(monkeypatch, status):
    a = NaukriAdapter(FakeBrowser())
    monkeypatch.setattr(a, "_capture_json", fake_capture(status=status, data=None, final_url=OK_URL))
    with pytest.raises(PortalNeedsLogin):
        await a.discover(spec())


async def test_other_status_raises_portal_error(monkeypatch):
    a = NaukriAdapter(FakeBrowser())
    monkeypatch.setattr(a, "_capture_json", fake_capture(status=500, data=None, final_url=OK_URL))
    with pytest.raises(PortalError):
        await a.discover(spec())


async def test_discover_parses_and_stops_on_short_page(monkeypatch):
    a = NaukriAdapter(FakeBrowser(), max_pages=3)
    monkeypatch.setattr(a, "_capture_json", fake_capture(status=200, data=load("search_sample.json"), final_url=OK_URL))
    monkeypatch.setattr("jobapp.portals.naukri.adapter.asyncio.sleep", no_sleep)
    assert len(await a.discover(spec())) == 2


async def test_fetch_details_parses(monkeypatch):
    a = NaukriAdapter(FakeBrowser())
    monkeypatch.setattr(a, "_capture_json", fake_capture(status=200, data=load("detail_sample.json"), final_url=OK_URL))
    d = await a.fetch_details(posting())
    assert d.description


async def test_fetch_details_falls_back_without_json(monkeypatch):
    a = NaukriAdapter(FakeBrowser())
    monkeypatch.setattr(a, "_capture_json", fake_capture(status=200, data=None, final_url=OK_URL))
    d = await a.fetch_details(posting(description="mail hr@acme.com now"))
    assert d.description == "mail hr@acme.com now" and d.emails == ("hr@acme.com",)


def _page(n_ok, n_skipped=0):
    item = load("search_sample.json")["jobDetails"][0]
    items = [{**item, "jobId": f"J{i}"} for i in range(n_ok)]
    items += [{"jobId": None} for _ in range(n_skipped)]
    return {"jobDetails": items}


def _scripted(monkeypatch, a, pages):
    calls = []
    sleeps = []

    async def cap(page, url, marker):
        calls.append(url)
        return 200, pages[min(len(calls), len(pages)) - 1], OK_URL

    async def sleep(s):
        sleeps.append(s)

    monkeypatch.setattr(a, "_capture_json", cap)
    monkeypatch.setattr("jobapp.portals.naukri.adapter.asyncio.sleep", sleep)
    return calls, sleeps


async def test_full_page_continues_with_sleep(monkeypatch):
    a = NaukriAdapter(FakeBrowser(), max_pages=3)
    calls, sleeps = _scripted(monkeypatch, a, [_page(20), _page(2)])
    assert len(await a.discover(spec())) == 22
    assert len(calls) == 2 and len(sleeps) == 1 and 4 <= sleeps[0] <= 9


async def test_max_pages_caps_loop(monkeypatch):
    a = NaukriAdapter(FakeBrowser(), max_pages=2)
    calls, sleeps = _scripted(monkeypatch, a, [_page(20)])
    await a.discover(spec())
    assert len(calls) == 2 and len(sleeps) == 1


async def test_skipped_item_counts_toward_page_size(monkeypatch):
    a = NaukriAdapter(FakeBrowser(), max_pages=3)
    calls, _ = _scripted(monkeypatch, a, [_page(19, 1), _page(1)])
    assert len(await a.discover(spec())) == 20
    assert len(calls) == 2

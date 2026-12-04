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

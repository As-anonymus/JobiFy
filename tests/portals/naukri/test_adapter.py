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
    assert d.description and d.complete


async def test_fetch_details_falls_back_without_json(monkeypatch):
    a = NaukriAdapter(FakeBrowser())
    monkeypatch.setattr(a, "_capture_json", fake_capture(status=200, data=None, final_url=OK_URL))
    d = await a.fetch_details(posting(description="mail hr@acme.com now"))
    assert d.description == "mail hr@acme.com now" and d.emails == ("hr@acme.com",)
    assert d.complete is False  # external_url unknown: never auto-queued


def _page(n_ok, n_skipped=0, start=0):
    item = load("search_sample.json")["jobDetails"][0]
    items = [{**item, "jobId": f"J{i}"} for i in range(start, start + n_ok)]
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
    calls, sleeps = _scripted(monkeypatch, a, [_page(20), _page(2, start=100)])
    assert len(await a.discover(spec(keywords=("x",)))) == 22
    assert len(calls) == 2 and len(sleeps) == 1 and 4 <= sleeps[0] <= 9


async def test_max_pages_caps_loop(monkeypatch):
    a = NaukriAdapter(FakeBrowser(), max_pages=2)
    calls, sleeps = _scripted(monkeypatch, a, [_page(20)])
    await a.discover(spec(keywords=("x",)))
    assert len(calls) == 2 and len(sleeps) == 1


async def test_skipped_item_counts_toward_page_size(monkeypatch):
    a = NaukriAdapter(FakeBrowser(), max_pages=3)
    calls, _ = _scripted(monkeypatch, a, [_page(19, 1), _page(1, start=100)])
    assert len(await a.discover(spec(keywords=("x",)))) == 20
    assert len(calls) == 2


async def test_ten_keywords_run_two_searches_deduped(monkeypatch):
    import random
    from urllib.parse import parse_qs, urlparse

    kws = tuple(f"kw{i}" for i in range(10))
    a = NaukriAdapter(FakeBrowser(), rng=random.Random(1))
    calls, sleeps = _scripted(monkeypatch, a, [_page(20)])
    found = await a.discover(spec(keywords=kws))
    ks = [parse_qs(urlparse(u).query)["k"][0] for u in calls]
    assert len(calls) == 4 and ks[0] == "kw0" and ks[1] == "kw0" and ks[2] == ks[3] != "kw0"
    assert len({p.portal_job_id for p in found}) == len(found) == 20
    page_gaps = [s for s in sleeps if s <= 9]
    kw_gaps = [s for s in sleeps if s > 9]
    assert len(page_gaps) == 2 and len(kw_gaps) == 1 and 20 <= kw_gaps[0] <= 60


async def test_single_keyword_one_search_no_gap(monkeypatch):
    a = NaukriAdapter(FakeBrowser())
    calls, sleeps = _scripted(monkeypatch, a, [_page(3)])
    await a.discover(spec(keywords=("only",)))
    assert len(calls) == 1 and sleeps == []


async def test_login_wall_on_second_keyword_raises(monkeypatch):
    a = NaukriAdapter(FakeBrowser())
    n = 0

    async def cap(page, url, marker):
        nonlocal n
        n += 1
        return (200, _page(3), OK_URL) if n == 1 else (200, None, "https://www.naukri.com/nlogin/login")

    async def sleep(s):
        pass

    monkeypatch.setattr(a, "_capture_json", cap)
    monkeypatch.setattr("jobapp.portals.naukri.adapter.asyncio.sleep", sleep)
    with pytest.raises(PortalNeedsLogin):
        await a.discover(spec(keywords=("a", "b")))


def test_pick_keywords_dedupes_and_drops_blanks():
    import random

    a = NaukriAdapter(FakeBrowser(), rng=random.Random(1))
    assert a._pick_keywords(spec(keywords=("AI", " ", "ai", "AI ", ""))) == ["AI"]
    picked = a._pick_keywords(spec(keywords=("a", "A", "", "b", "B")))
    assert picked == ["a", "b"]


async def test_second_keyword_error_keeps_first_results(monkeypatch):
    a = NaukriAdapter(FakeBrowser())
    n = 0

    async def cap(page, url, marker):
        nonlocal n
        n += 1
        return (200, _page(3), OK_URL) if n == 1 else (500, None, OK_URL)

    async def sleep(s):
        pass

    monkeypatch.setattr(a, "_capture_json", cap)
    monkeypatch.setattr("jobapp.portals.naukri.adapter.asyncio.sleep", sleep)
    found = await a.discover(spec(keywords=("a", "b")))
    assert len(found) == 3


async def test_first_keyword_error_still_raises(monkeypatch):
    a = NaukriAdapter(FakeBrowser())

    async def cap(page, url, marker):
        return 500, None, OK_URL

    monkeypatch.setattr(a, "_capture_json", cap)
    with pytest.raises(PortalError):
        await a.discover(spec(keywords=("a", "b")))


def test_pick_keywords_case_duplicates_across_seeds():
    import random

    for seed in range(10):
        a = NaukriAdapter(FakeBrowser(), rng=random.Random(seed))
        assert a._pick_keywords(spec(keywords=("a", "A", "b"))) == ["a", "b"]

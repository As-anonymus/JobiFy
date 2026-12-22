"""Internet drops: sites wait instead of failing, and go on by themselves when the connection returns."""
import asyncio
import random
from datetime import timedelta

import pytest
from helpers import NOW, FakeAdapter, no_sleep
from sqlalchemy.orm import Session

from jobapp import net, scanner
from jobapp.models import PortalState
from jobapp.portals.base import PortalError
from jobapp.scanner import ScanScheduler, run_scan


def _set(engine, portal, health, error=""):
    with Session(engine) as s:
        state = s.get(PortalState, portal) or PortalState(portal=portal)
        state.health, state.last_error = health, error
        s.add(state)
        s.commit()


def _health(engine, portal):
    with Session(engine) as s:
        state = s.get(PortalState, portal)
        return state.health, state.last_error


async def test_scan_during_a_drop_waits_and_a_site_error_stays_an_error(session, profile_row, is_online):
    is_online.value = False
    result = await run_scan(session, FakeAdapter(raises=PortalError("page failed")), NOW, no_sleep, no_sleep)
    state = session.get(PortalState, "naukri")
    assert result["offline"] and (state.health, state.last_error) == ("offline", "No internet, waiting")
    is_online.value = True
    await run_scan(session, FakeAdapter(raises=PortalError("page failed")), NOW, no_sleep, no_sleep)
    assert (state.health, state.last_error) == ("error", "page failed")


async def test_chromes_own_words_count_even_if_the_connection_is_back(session, profile_row):
    await run_scan(session, FakeAdapter(raises=PortalError("Page.goto: net::ERR_INTERNET_DISCONNECTED")), NOW,
                   no_sleep, no_sleep)
    assert session.get(PortalState, "naukri").health == "offline"


async def test_a_drop_keeps_the_stop_after_failures(session, profile_row, is_online):
    stopped = "Stopped after 3 failures in a row: x"
    state = session.get(PortalState, "naukri")
    state.health, state.last_error = "error", stopped
    session.commit()
    is_online.value = False
    await run_scan(session, FakeAdapter(raises=PortalError("x")), NOW, no_sleep, no_sleep)
    assert (state.health, state.last_error) == ("error", stopped)


async def test_sites_go_on_when_the_connection_returns(engine, monkeypatch, is_online):
    monkeypatch.setattr(scanner, "now_utc", lambda: NOW)
    monkeypatch.setattr(scanner, "CONNECTION_CHECK_SECONDS", 0.01)
    kicked, scheduled = [], []
    sched = ScanScheduler(lambda: Session(engine), {"naukri": FakeAdapter(), "workday": FakeAdapter(),
                                                    "indeed": FakeAdapter()}, random.Random(1),
                          after_scan=kicked.append)
    monkeypatch.setattr(sched, "_schedule", lambda portal, at: scheduled.append((portal, at)))
    for portal in ("naukri", "workday", "indeed"):
        _set(engine, portal, "offline", net.NO_INTERNET)
    _set(engine, "greenhouse", "error", "All Greenhouse boards failed")
    is_online.value = False
    sched.watch_connection()
    await asyncio.sleep(0.05)
    assert _health(engine, "naukri")[0] == "offline" and scheduled == []
    is_online.value = True
    await asyncio.wait_for(sched._net_watch, 2)
    assert _health(engine, "naukri") == _health(engine, "workday") == _health(engine, "indeed") == ("ok", "")
    assert _health(engine, "greenhouse")[0] == "error"
    assert sorted(p for p, _ in scheduled) == ["naukri", "workday"]  # paid sources keep their schedule
    assert all(NOW < at <= NOW + timedelta(seconds=30) for _, at in scheduled)
    assert sorted(kicked) == ["naukri", "workday"]
    # losing the connection again right away waits for the normal scan: no scan loop
    _set(engine, "naukri", "offline")
    sched._back_online()
    assert len(scheduled) == 2 and _health(engine, "naukri")[0] == "ok"


async def test_a_dropped_scan_starts_the_watch_and_a_normal_one_does_not(engine, monkeypatch):
    for result, watched in (({"offline": True}, 1), ({"new": 0}, 0)):
        async def fake(*a, **k):
            return result

        monkeypatch.setattr(scanner, "run_scan", fake)
        monkeypatch.setattr(scanner, "now_utc", lambda: NOW)
        sched = ScanScheduler(lambda: Session(engine), {"naukri": FakeAdapter()}, random.Random(1))
        calls = []
        monkeypatch.setattr(sched, "_schedule", lambda *a: None)
        monkeypatch.setattr(sched, "watch_connection", lambda: calls.append(1))
        await sched._run("naukri")
        assert len(calls) == watched


async def test_stop_ends_the_watch(engine, is_online):
    is_online.value = False
    sched = ScanScheduler(lambda: Session(engine), {"naukri": FakeAdapter()}, random.Random(1))
    sched.watch_connection()
    await sched.stop()
    assert sched._net_watch.done()


@pytest.mark.parametrize("reach,expected", [((True, False), True), ((False, False), False)])
async def test_one_answer_is_enough(monkeypatch, reach, expected):
    import importlib

    fresh = importlib.util.module_from_spec(importlib.util.find_spec("jobapp.net"))
    fresh.__spec__.loader.exec_module(fresh)
    answers = iter(reach)

    async def fake(host, port):
        return next(answers)

    monkeypatch.setattr(fresh, "_reaches", fake)
    assert await fresh.online() is expected

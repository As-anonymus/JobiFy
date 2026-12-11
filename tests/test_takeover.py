import asyncio
import logging

import pytest
from takeover_fakes import FakePage, drain, settle

from jobapp.portals.base import ApplyResult
from jobapp.takeover import (TakeoverRegistry, TakeoverSession, drive, host_allowed, takeover_eligible)


def _session(**kw):
    kw.setdefault("fps", 100)
    return TakeoverSession(1, kw.pop("portal", "naukri"), **kw)


async def _live(sess, page=None):
    """Start a hand-over and wait until the stream is up."""
    page = page or FakePage()
    task = asyncio.create_task(sess.hand_over(page))
    for _ in range(50):
        await asyncio.sleep(0.005)
        if page.cdp.methods("Page.startScreencast"):
            break
    return page, task


@pytest.mark.parametrize("portal,url,ok", [
    ("naukri", "https://www.naukri.com/job", True),
    ("naukri", "https://naukri.com/", True),
    ("naukri", "https://evilnaukri.com/", False),
    ("naukri", "https://naukri.com.evil.io/", False),
    ("workday", "https://acme.wd5.myworkdayjobs.com/x", True),
    ("workday", "https://acme.myworkday.com/x", True),
    ("workday", "https://www.workday.com/", True),
    ("workday", "https://naukri.com/", False),
    ("linkedin", "https://www.linkedin.com/jobs/view/1", True),
    ("linkedin", "https://linkedin.com/", True),
    ("linkedin", "https://notlinkedin.com/", False),
    ("naukri", "about:blank", True),
    ("naukri", "file:///etc/passwd", False),
    ("naukri", "data:text/html,hi", False),
])
def test_host_allowlist(portal, url, ok):
    assert host_allowed(portal, url) is ok


async def test_stream_starts_with_spec_settings_and_sends_frames_with_page_size():
    sess = _session()
    q = sess.subscribe()
    page, task = await _live(sess)
    start = page.cdp.methods("Page.startScreencast")[0]
    assert start["format"] == "jpeg" and start["quality"] == 60 and start["maxWidth"] == 1280
    assert page.viewports[0] == {"width": 1280, "height": 900}
    page.cdp.frame(data="AAAA", w=1280, h=900, sid=7)
    await asyncio.sleep(0.05)
    assert page.cdp.methods("Page.screencastFrameAck") == [{"sessionId": 7}]
    msgs = drain(q)
    assert {"type": "state", "state": "live"} in msgs
    assert {"type": "frame", "data": "AAAA", "w": 1280, "h": 900} in msgs
    sess.done()
    assert await task == "done"
    assert page.cdp.methods("Page.stopScreencast") and page.cdp.detached
    assert page.viewports[-1] == {"width": 1366, "height": 860}  # restored


async def test_frames_are_throttled_to_the_pump_rate_and_only_the_newest_is_sent():
    sess = _session(fps=10)
    q = sess.subscribe()
    page, task = await _live(sess)
    drain(q)
    for i in range(20):
        page.cdp.frame(data=f"F{i}", sid=i)
    await asyncio.sleep(0.15)
    frames = [m for m in drain(q) if m["type"] == "frame"]
    assert 1 <= len(frames) <= 3 and frames[-1]["data"] == "F19"
    sess.cancel()
    await task


async def test_input_mapping():
    sess = _session()
    page, task = await _live(sess)
    cdp = page.cdp
    await sess.handle_input({"type": "tap", "x": 100.5, "y": 200})
    mouse = cdp.methods("Input.dispatchMouseEvent")
    assert [m["type"] for m in mouse] == ["mouseMoved", "mousePressed", "mouseReleased"]
    assert mouse[1]["x"] == 100.5 and mouse[1]["y"] == 200 and mouse[1]["button"] == "left" and mouse[1]["clickCount"] == 1
    await sess.handle_input({"type": "text", "text": "hello"})
    assert cdp.methods("Input.insertText") == [{"text": "hello"}]
    await sess.handle_input({"type": "key", "key": "Enter"})
    keys = cdp.methods("Input.dispatchKeyEvent")
    assert [k["type"] for k in keys] == ["keyDown", "keyUp"] and keys[0]["key"] == "Enter"
    assert keys[0]["windowsVirtualKeyCode"] == 13
    await sess.handle_input({"type": "wheel", "x": 5, "y": 6, "dy": 120})
    wheel = cdp.methods("Input.dispatchMouseEvent")[-1]
    assert wheel["type"] == "mouseWheel" and wheel["deltaY"] == 120 and wheel["deltaX"] == 0
    n = len(cdp.sent)
    for bad in ({"type": "key", "key": "F12"}, {"type": "tap", "x": "a", "y": 1}, {"type": "tap", "x": float("inf"), "y": 1},
                {"type": "nope"}, {"type": "text", "text": ""}, "not a dict"):
        await sess.handle_input(bad)
    assert len(cdp.sent) == n
    sess.cancel()
    await task


async def test_typed_text_never_reaches_the_logs(caplog):
    caplog.set_level(logging.DEBUG)
    sess = _session()
    page, task = await _live(sess)

    async def boom(method, params=None):
        raise RuntimeError(f"CDP failed on {params}")  # an error that carries the typed text

    page.cdp.send = boom
    await sess.handle_input({"type": "text", "text": "hunter2-secret"})
    sess.cancel()
    await task
    assert "hunter2-secret" not in caplog.text
    assert "input relay failed" in caplog.text


async def test_done_then_second_handover_is_refused():
    sess = _session()
    page, task = await _live(sess)
    sess.done()
    assert await task == "done"
    assert await sess.hand_over(page) == "guard"


async def test_cancel_before_handover_returns_cancel_at_once():
    sess = _session()
    sess.cancel()
    assert await sess.hand_over(FakePage()) == "cancel"


async def test_cancel_and_timeout_are_not_handed_over_again():
    sess = _session()
    page, task = await _live(sess)
    sess.cancel()
    assert await task == "cancel"
    assert await sess.hand_over(page) == "cancel"


async def test_idle_warning_then_timeout_and_input_resets():
    sess = _session(idle_timeout=0.4, warn_after=0.15)
    q = sess.subscribe()
    page, task = await _live(sess)
    await asyncio.sleep(0.25)
    assert sess.state == "warning"
    await sess.handle_input({"type": "wheel", "x": 1, "y": 1, "dy": 1})  # owner input resets the timer
    assert sess.state == "live"
    assert await asyncio.wait_for(task, 2) == "timeout"
    states = [m["state"] for m in drain(q) if m["type"] == "state"]
    assert "warning" in states


async def test_offhost_blanks_the_stream_and_ignores_input_until_back():
    sess = _session()
    q = sess.subscribe()
    page, task = await _live(sess)
    page.url = "https://login.example.org/sso"
    await asyncio.sleep(0.05)
    assert sess.state == "offhost"
    msgs = drain(q)
    assert {"type": "state", "state": "offhost", "host": "login.example.org"} in msgs
    page.cdp.frame()
    await sess.handle_input({"type": "tap", "x": 1, "y": 1})
    await asyncio.sleep(0.05)
    assert not page.cdp.methods("Input.dispatchMouseEvent")
    assert not [m for m in drain(q) if m["type"] == "frame"]
    page.url = "https://www.naukri.com/back"
    await asyncio.sleep(0.05)
    assert sess.state == "live"
    sess.cancel()
    await task


async def test_popup_off_the_allowlist_is_closed_and_an_allowed_one_is_followed():
    sess = _session()
    page, task = await _live(sess)
    bad = FakePage("https://evil.example.com/")
    page.context.popup(bad)
    await settle(20)
    await asyncio.sleep(0.02)
    assert bad.closed
    good = FakePage("https://www.naukri.com/popup", cdp=None)
    page.context.popup(good)
    await asyncio.sleep(0.05)
    assert not good.closed and sess._current is good
    sess.cancel()
    await task


async def test_input_is_ignored_when_nothing_is_handed_over():
    sess = _session()
    await sess.handle_input({"type": "tap", "x": 1, "y": 1})  # no stream: nothing to send, no error


async def test_close_tells_subscribers_the_new_status():
    sess = _session()
    q = sess.subscribe()
    sess.close("applied", "done")
    assert drain(q)[-1] == {"type": "state", "state": "ended", "reason": "done", "status": "applied"}


async def test_handover_pushes_back_the_deadlines_it_took():
    sess = _session()
    seen = []
    sess.after_handover(seen.append)
    async with asyncio.timeout(10) as deadline:
        sess.watch(deadline)
        before = deadline.when()
        page, task = await _live(sess)
        await asyncio.sleep(0.2)
        assert deadline.when() is None  # stopped while the owner drives
        sess.done()
        await task
        assert deadline.when() >= before + 0.15
    assert seen and seen[0] >= 0.15


async def test_abandoned_session_calls_back_after_the_grace_period():
    called = []
    sess = _session(grace=0.1, on_abandon=lambda: called.append(1))
    q = sess.subscribe()
    sess.unsubscribe(q)
    await asyncio.sleep(0.2)
    assert called == [1]
    q = sess.subscribe()  # coming back inside the grace period cancels it
    sess2 = _session(grace=0.2, on_abandon=lambda: called.append(2))
    q2 = sess2.subscribe()
    sess2.unsubscribe(q2)
    sess2.subscribe()
    await asyncio.sleep(0.3)
    assert called == [1]


async def test_registry_allows_one_session():
    reg = TakeoverRegistry()
    reg.add(TakeoverSession(1, "naukri"))
    with pytest.raises(RuntimeError):
        reg.add(TakeoverSession(2, "naukri"))
    reg.drop(1)
    assert reg.live() is None


# -- drive: the adapters' shared re-read ---------------------------------------------------------------


async def _run_drive(result, action, *, confirmed=False, resumed=None):
    sess = _session()
    calls = {"resume": 0}
    page = FakePage()

    async def conf():
        return confirmed

    async def resume():
        calls["resume"] += 1
        return resumed

    drv = asyncio.create_task(drive(sess, page, result, confirmed=conf, resume=resume))
    for _ in range(50):
        await asyncio.sleep(0.005)
        if page.cdp.methods("Page.startScreencast"):
            break
    getattr(sess, action)()
    return await asyncio.wait_for(drv, 2), calls, sess


NEEDS = ApplyResult("needs_answer")
FAILED = ApplyResult("failed", reason="CAPTCHA on Acme")


async def test_drive_done_on_a_confirmation_is_applied():
    result, calls, _ = await _run_drive(NEEDS, "done", confirmed=True)
    assert result.outcome == "applied" and calls["resume"] == 0


async def test_drive_done_without_confirmation_resumes_once():
    result, calls, sess = await _run_drive(NEEDS, "done", resumed=ApplyResult("applied"))
    assert result.outcome == "applied" and calls["resume"] == 1


async def test_loop_guard_second_stop_goes_back_to_the_owner_without_reentry():
    again = ApplyResult("needs_answer", reason="still stuck")
    result, calls, sess = await _run_drive(NEEDS, "done", resumed=again)
    assert result is again and calls["resume"] == 1
    # the adapter's second stuck step would call drive again: refused, no new hand-over
    page = FakePage()
    result2 = await drive(sess, page, again, confirmed=lambda: asyncio.sleep(0, False), resume=lambda: None)
    assert result2 is again and not page.cdp.methods("Page.startScreencast")


async def test_drive_failure_after_done_is_only_checked_for_a_confirmation():
    result, calls, _ = await _run_drive(FAILED, "done", confirmed=False)
    # never resumes after a challenge / failure; the owner gets it back with a note
    assert result.outcome == "needs_answer" and "no confirmation" in result.reason and calls["resume"] == 0


async def test_drive_cancel_returns_the_original_result():
    result, calls, _ = await _run_drive(NEEDS, "cancel")
    assert result is NEEDS and calls["resume"] == 0


async def test_drive_cancel_with_a_confirmation_is_applied():
    # The owner finished on the page and left without "I'm done" (the dropped socket became a cancel).
    for action in ("cancel",):
        result, calls, sess = await _run_drive(NEEDS, action, confirmed=True)
        assert result.outcome == "applied" and calls["resume"] == 0 and sess.reason == "done"


async def test_drive_cancel_when_the_check_fails_stays_a_cancel():
    sess = _session()
    page = FakePage()

    async def boom():
        raise RuntimeError("page closed")

    drv = asyncio.create_task(drive(sess, page, NEEDS, confirmed=boom, resume=None))
    for _ in range(50):
        await asyncio.sleep(0.005)
        if page.cdp.methods("Page.startScreencast"):
            break
    sess.cancel()
    assert await asyncio.wait_for(drv, 2) is NEEDS


async def test_drive_skips_applied_and_external_links():
    sess = _session()
    for r in (ApplyResult("applied"), ApplyResult("failed", reason="x", external_url="https://x.com")):
        assert await drive(sess, FakePage(), r, confirmed=None, resume=None) is r


# -- eligibility ------------------------------------------------------------------------------------


def test_eligibility(make_application, session):
    a = make_application(status="needs_answer")
    assert takeover_eligible(a)
    a.status, a.last_error = "failed", "CAPTCHA on Acme"
    assert takeover_eligible(a)
    a.last_error = "Submitted — no confirmation seen; check LinkedIn's Applied jobs"
    assert not takeover_eligible(a)
    a.last_error, a.status = "", "matched"
    assert not takeover_eligible(a)
    a.status = "needs_answer"
    a.job.portal, a.job.external_kind = "careers", "other"
    assert not takeover_eligible(a)  # company-site job: no adapter
    a.job.portal, a.job.external_kind = "naukri", "workday"
    assert takeover_eligible(a)
    a.job.portal, a.job.external_kind, a.job.external_url = "linkedin", None, "https://www.linkedin.com/jobs/view/1"
    assert takeover_eligible(a)


# -- review round 1 -----------------------------------------------------------------------------------


async def test_input_is_dropped_at_once_when_the_page_went_off_host_between_pump_ticks():
    sess = _session(fps=0.1)  # the pump would not notice for 10 s
    page, task = await _live(sess)
    page.url = "https://evil.example/"
    await sess.handle_input({"type": "tap", "x": 1, "y": 1})
    assert not page.cdp.methods("Input.dispatchMouseEvent") and sess.state == "offhost"
    sess.cancel()
    await task


async def test_state_leaves_live_when_the_handover_ends():
    sess = _session()
    page, task = await _live(sess)
    sess.done()
    await task
    assert sess.state == "waiting" and not sess.is_live


async def test_cancel_before_handover_cancels_the_adapter_task_and_later_handovers_say_cancel():
    sess = _session()

    async def adapter():
        sess.bind_task(asyncio.current_task())
        await asyncio.sleep(10)

    t = asyncio.create_task(adapter())
    await asyncio.sleep(0.01)
    sess.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t
    assert sess.stop_requested and sess.reason == "cancel"
    assert await sess.hand_over(FakePage()) == "cancel"


async def test_cancel_during_the_resume_after_done_stops_it():
    sess = _session()
    page, task = await _live(sess)
    sess.done()
    await task  # resumed is now True: hand_over would say "guard"
    sess.cancel()
    assert sess.stop_requested and await sess.hand_over(page) == "cancel"


async def test_input_bounds_and_size_limits():
    sess = _session()
    page, task = await _live(sess)
    page.cdp.frame(w=800, h=600)
    await sess.handle_input({"type": "tap", "x": -50, "y": 99999})
    tap = page.cdp.methods("Input.dispatchMouseEvent")[1]
    assert (tap["x"], tap["y"]) == (0.0, 600.0)
    await sess.handle_input({"type": "wheel", "x": 5, "y": 5, "dy": 1e9})
    assert page.cdp.methods("Input.dispatchMouseEvent")[-1]["deltaY"] == 10_000
    await sess.handle_input({"type": "text", "text": "x" * 2001})  # rejected, not truncated
    assert not page.cdp.methods("Input.insertText")
    await sess.handle_input({"type": "text", "text": "x" * 2000})
    assert len(page.cdp.methods("Input.insertText")[0]["text"]) == 2000
    sess.cancel()
    await task

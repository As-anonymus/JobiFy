"""A job finished in the robot's real Chrome window, or in the owner's own browser, instead of the live view."""
import asyncio

import pytest
from takeover_fakes import FakeCdp, FakePage, drain

from jobapp import takeover as t
from jobapp.portals.base import ApplyResult
from jobapp.takeover import NO_CONFIRMATION_NOTE, TakeoverSession, drive


class WindowCdp(FakeCdp):
    def __init__(self):
        super().__init__()
        self.bounds = {"left": 22, "top": 33, "width": 1282, "height": 835, "windowState": "normal"}

    async def send(self, method, params=None):
        await super().send(method, params)
        if method == "Browser.getWindowForTarget":
            return {"windowId": 7, "bounds": dict(self.bounds)}
        if method == "Browser.setWindowBounds":
            self.bounds.update(params["bounds"])


class WindowPage(FakePage):
    def __init__(self, url="https://jobs.example.com/1"):
        super().__init__(url, WindowCdp())
        self.shut = False

    def is_closed(self):
        return self.shut

    async def bring_to_front(self):
        pass

    def remove_listener(self, event, fn):
        self.handlers.pop(event, None)

    async def evaluate(self, js):
        if "avail" in js:
            return [0, 33, 1470, 836]
        return [self.cdp.bounds["width"], self.cdp.bounds["height"] - 88]


class Browser:
    def __init__(self):
        self.calls = []

    async def show(self, portal):
        self.calls.append(("show", portal))

    async def hide(self, portal):
        self.calls.append(("hide", portal))


class Chooser:
    def __init__(self, page):
        self.page, self.files = page, None

    async def set_files(self, path):
        self.files = path


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(t, "WINDOW_SETTLE_S", 0)


async def live(sess, page):
    task = asyncio.create_task(sess.hand_over(page))
    for _ in range(100):
        await asyncio.sleep(0.005)
        if page.cdp.methods("Page.startScreencast"):
            return task
    raise AssertionError("never live")


async def test_the_window_is_full_size_in_front_and_hidden_again_afterwards():
    page, browser = WindowPage(), Browser()
    sess = TakeoverSession(1, "sites", site=True, fps=100, allowed_hosts={"jobs.example.com"}, url=page.url)
    q = sess.subscribe()
    task = await live(sess, page)
    await sess.open_window(browser)
    assert page.viewports[-1] == {"width": 1470, "height": 748}  # the page fills its window
    page.cdp.bounds.update(width=1000, height=700)  # the owner makes the window smaller
    await asyncio.sleep(0.05)
    assert page.viewports[-1] == {"width": 1000, "height": 612}
    states = [m for m in drain(q) if m["type"] == "state"]
    assert states[-1] == {"type": "state", "state": "live", "site": True, "where": "window", "url": page.url}
    sess.done()
    assert await task == "done"
    assert browser.calls == [("show", "sites"), ("hide", "sites")]
    assert page.viewports[-1] == {"width": 1366, "height": 860}  # the robot's own size again


async def test_the_take_over_outlives_the_closed_live_view():
    page, ended = WindowPage(), []
    sess = TakeoverSession(1, "sites", site=True, fps=100, grace=0.01, on_abandon=lambda: ended.append(1))
    q = sess.subscribe()
    task = await live(sess, page)
    await sess.open_window(Browser())
    sess.unsubscribe(q)
    await asyncio.sleep(0.05)
    assert not ended and sess.is_live and sess.idle_timeout == 60 * 60
    sess.cancel()
    assert await task == "cancel"


@pytest.mark.parametrize("url,attached", [("https://apply.elsewhere.com/x", True), ("file:///etc/passwd", False)])
async def test_the_resume_is_attached_on_any_web_page_the_owner_uses_in_the_window(tmp_path, url, attached):
    resume = tmp_path / "r.pdf"
    resume.write_bytes(b"%PDF")
    page = WindowPage("https://www.naukri.com/job/1")
    sess = TakeoverSession(1, "naukri", fps=100, resume_path=resume)
    task = await live(sess, page)
    assert "filechooser" not in page.handlers
    await sess.open_window(Browser())
    page.url = url
    chooser = Chooser(page)
    page.handlers["filechooser"](chooser)
    await asyncio.sleep(0.02)
    assert (chooser.files == resume) is attached
    assert sess.state == "live"  # leaving the site doesn't lock the owner out of "I'm done"
    sess.done()
    await task


async def test_a_closed_window_still_waits_for_the_owners_answer():
    page = WindowPage()
    sess = TakeoverSession(1, "naukri", fps=100)
    q = sess.subscribe()

    async def confirmed():
        raise RuntimeError("Target page has been closed")

    async def resume():
        raise AssertionError("never resumed on a closed page")

    task = asyncio.create_task(drive(sess, page, ApplyResult("needs_answer"), confirmed=confirmed, resume=resume))
    while not page.cdp.methods("Page.startScreencast"):
        await asyncio.sleep(0.005)
    await sess.open_window(Browser())
    page.shut = True
    await asyncio.sleep(0.05)
    assert sess.is_live and [m for m in drain(q) if m["type"] == "state"][-1]["closed"] is True
    with pytest.raises(RuntimeError):
        await sess.open_window(Browser())
    sess.done()
    result = await task
    assert (result.outcome, result.reason) == ("needs_answer", NO_CONFIRMATION_NOTE)  # never sent a second time


async def test_work_in_the_window_keeps_it_open_but_not_forever(monkeypatch):
    page = WindowPage()
    sess = TakeoverSession(1, "sites", site=True, fps=100)
    task = await live(sess, page)
    monkeypatch.setattr(t, "WINDOW_IDLE_S", 1000.0)
    monkeypatch.setattr(t, "WINDOW_MAX_S", 0.2)
    await sess.open_window(Browser())
    before = sess._last_input
    await asyncio.sleep(0.02)
    page.cdp.frame()
    assert sess._last_input > before
    assert await asyncio.wait_for(task, 5) == "timeout"


def test_endpoints_for_a_job(owner_client):
    class Sess:
        ended, is_live, site, portal, calls = False, True, True, "sites", []

        async def open_window(self, browser):
            self.calls.append("window")

        async def use_own_browser(self):
            self.calls.append("own")

    registry, sess = owner_client.app.state.takeovers, Sess()
    assert owner_client.post("/api/takeover/5/own-browser").status_code == 409
    registry._sessions[5] = sess
    try:
        assert owner_client.post("/api/takeover/5/mac-screen").status_code == 204
        assert owner_client.post("/api/takeover/5/own-browser").status_code == 204
        assert sess.calls == ["window", "own"]
        sess.site = False
        assert owner_client.post("/api/takeover/5/own-browser").status_code == 409
    finally:
        registry.drop(5)


def test_home_leads_back_to_the_open_take_over(owner_client, session, make_application):
    from jobapp.takeover import TakeoverSession as S

    assert owner_client.get("/api/home").json()["takeover"] is None
    app, registry = make_application(status="takeover"), owner_client.app.state.takeovers
    registry.add(S(app.id, "sites", site=True))
    try:
        got = owner_client.get("/api/home").json()["takeover"]
        assert got == {"id": app.id, "title": app.job.title, "company": app.job.company}
    finally:
        registry.drop(app.id)
    registry.add(S(-101, "naukri"))  # a sign-in is not a job
    try:
        assert owner_client.get("/api/home").json()["takeover"] is None
    finally:
        registry.drop(-101)

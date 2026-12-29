import pytest
import asyncio

from playwright.async_api import Error as PlaywrightError

import jobapp.browser as browser_mod
from jobapp.browser import BrowserManager

_REAL_HIDE = browser_mod.hide_chrome


@pytest.fixture(autouse=True)
def _no_real_hiding(monkeypatch):
    monkeypatch.setattr(browser_mod, "hide_chrome", lambda d: False)
    monkeypatch.setattr(browser_mod, "LAUNCH_HIDE_SECONDS", 0.01)
    monkeypatch.setattr(browser_mod, "TAB_HIDE_SECONDS", 0.01)


class FakeCtx:
    def __init__(self, fail=False, hang=False):
        self.fail, self.hang, self.closed = fail, hang, False
        self.handlers = {}

    def on(self, event, handler):
        self.handlers.setdefault(event, []).append(handler)

    def fire(self, event):
        for h in self.handlers.get(event, []):
            h(self)

    async def close(self):
        self.closed = True
        if self.hang:
            await asyncio.Event().wait()
        if self.fail:
            raise RuntimeError("boom")
        self.fire("close")


class FakePw:
    def __init__(self, ctxs):
        self.launches, self.stopped, self._ctxs = 0, False, list(ctxs)
        self.chromium = self
        self.kwargs = None

    async def launch_persistent_context(self, *a, **k):
        await asyncio.sleep(0)
        self.launches += 1
        self.kwargs = k
        return self._ctxs.pop(0) if self._ctxs else FakeCtx()

    async def stop(self):
        self.stopped = True


def _patch(monkeypatch, pw, starts):
    class Starter:
        async def start(self):
            starts.append(1)
            await asyncio.sleep(0)
            return pw

    monkeypatch.setattr(browser_mod, "async_playwright", lambda: Starter())


async def test_concurrent_context_launches_once(monkeypatch, tmp_path):
    pw, starts = FakePw([]), []
    _patch(monkeypatch, pw, starts)
    m = BrowserManager(tmp_path)
    a, b = await asyncio.gather(m.context("naukri"), m.context("naukri"))
    assert a is b and pw.launches == 1 and len(starts) == 1


async def test_close_continues_past_errors(monkeypatch, tmp_path):
    first, second = FakeCtx(fail=True), FakeCtx()
    pw = FakePw([first, second])
    _patch(monkeypatch, pw, [])
    m = BrowserManager(tmp_path)
    await m.context("a")
    await m.context("b")
    await m.close()
    assert first.closed and second.closed and pw.stopped
    assert m._contexts == {} and m._pw is None


async def test_launch_keeps_chrome_extensions_enabled(monkeypatch, tmp_path):
    """R27: the MDM kills Chrome when Playwright disables extensions."""
    pw = FakePw([])
    _patch(monkeypatch, pw, [])
    await BrowserManager(tmp_path).context("naukri")
    assert pw.kwargs["channel"] == "chrome"
    assert set(pw.kwargs["ignore_default_args"]) == {
        "--disable-extensions",
        "--disable-component-extensions-with-background-pages",
    }


async def test_closed_context_is_evicted_and_relaunched(monkeypatch, tmp_path):
    dead, fresh = FakeCtx(), FakeCtx()
    pw = FakePw([dead, fresh])
    _patch(monkeypatch, pw, [])
    m = BrowserManager(tmp_path)
    assert await m.context("naukri") is dead
    dead.fire("close")  # window closed or Chrome crashed
    assert "naukri" not in m._contexts
    assert await m.context("naukri") is fresh and pw.launches == 2


async def test_stale_close_event_keeps_newer_context(monkeypatch, tmp_path):
    old, new = FakeCtx(), FakeCtx()
    pw = FakePw([old, new])
    _patch(monkeypatch, pw, [])
    m = BrowserManager(tmp_path)
    await m.context("naukri")
    old.fire("close")
    await m.context("naukri")
    old.fire("close")  # late duplicate event from the old context
    assert m._contexts["naukri"] is new


async def test_drop_closes_and_forgets_context(monkeypatch, tmp_path):
    first, second = FakeCtx(), FakeCtx()
    pw = FakePw([first, second])
    _patch(monkeypatch, pw, [])
    m = BrowserManager(tmp_path)
    await m.context("naukri")
    await m.drop("naukri")
    assert first.closed and "naukri" not in m._contexts
    assert await m.context("naukri") is second
    await m.drop("missing")  # no-op


async def test_drop_gives_up_on_hung_close(monkeypatch, tmp_path):
    hung = FakeCtx(hang=True)
    pw = FakePw([hung])
    _patch(monkeypatch, pw, [])
    m = BrowserManager(tmp_path)
    await m.context("naukri")
    await asyncio.wait_for(m.drop("naukri", close_timeout=0.05), timeout=2)
    assert "naukri" not in m._contexts


@pytest.mark.parametrize("headless", [False, True])
async def test_default_keeps_fixed_viewport(monkeypatch, tmp_path, headless):
    # Production (main.py) is headed by default and must keep the fixed viewport.
    pw = FakePw([])
    _patch(monkeypatch, pw, [])
    await BrowserManager(tmp_path, headless=headless).context("naukri")
    assert pw.kwargs["viewport"] == {"width": 1366, "height": 860}
    assert "no_viewport" not in pw.kwargs and pw.kwargs["headless"] is headless


async def test_fit_window_uses_no_viewport_when_headed(monkeypatch, tmp_path):
    pw = FakePw([])
    _patch(monkeypatch, pw, [])
    await BrowserManager(tmp_path, headless=False, fit_window=True).context("naukri")
    assert pw.kwargs["no_viewport"] is True and "viewport" not in pw.kwargs and pw.kwargs["headless"] is False


async def test_fit_window_ignored_when_headless(monkeypatch, tmp_path):
    pw = FakePw([])
    _patch(monkeypatch, pw, [])
    await BrowserManager(tmp_path, headless=True, fit_window=True).context("naukri")
    assert pw.kwargs["viewport"] == {"width": 1366, "height": 860} and "no_viewport" not in pw.kwargs


async def test_context_keeps_the_renderer_running_behind_other_windows(tmp_path, monkeypatch):
    pw = FakePw([FakeCtx()])
    _patch(monkeypatch, pw, [])
    await BrowserManager(tmp_path).context("naukri")
    assert {"--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding"} <= set(pw.kwargs["args"])


class _Page:
    def __init__(self, closed=False):
        self.closed = closed

    def is_closed(self):
        return self.closed


class _PageWaiter:
    def __init__(self, ctx):
        self._ctx = ctx

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    @property
    def value(self):
        async def _v():
            return self._ctx.created[-1]
        return _v()


class _Cdp:
    def __init__(self, ctx, fail):
        self._ctx, self._fail = ctx, fail
        self.detached = False

    async def send(self, method, params=None):
        if self._fail:
            raise RuntimeError("cdp refused")
        if method == "Target.getTargetInfo":
            return {"targetInfo": {"browserContextId": "CTX1"}}
        self._ctx.sent.append((method, params))
        page = _Page()
        self._ctx.created.append(page)
        self._ctx.pages.append(page)

    async def detach(self):
        self.detached = True


class _Ctx:
    def __init__(self, pages, fail=False):
        self.pages, self.fail = pages, fail
        self.sent, self.created, self.windows, self.cdps = [], [], [], []

    async def new_page(self):
        page = _Page()
        self.windows.append(page)
        self.pages.append(page)
        return page

    async def new_cdp_session(self, page):
        assert not page.is_closed()
        cdp = _Cdp(self, self.fail)
        self.cdps.append(cdp)
        return cdp

    def expect_page(self, timeout=None):
        return _PageWaiter(self)


async def test_open_page_opens_a_background_tab_not_a_window():
    ctx = _Ctx([_Page(closed=True), _Page()])
    page = await browser_mod.open_page(ctx)
    assert ctx.sent == [("Target.createTarget", {"url": "about:blank", "background": True,
                                                    "browserContextId": "CTX1"})]
    assert page is ctx.created[0] and ctx.windows == []
    assert ctx.cdps[0].detached


async def test_open_page_keeps_an_anchor_window_when_none_is_open():
    ctx = _Ctx([])
    page = await browser_mod.open_page(ctx)
    assert len(ctx.windows) == 1  # one window, kept open as the anchor
    assert page is ctx.created[0] and page is not ctx.windows[0]


async def test_open_page_falls_back_to_a_new_window_when_cdp_fails():
    ctx = _Ctx([_Page()], fail=True)
    page = await browser_mod.open_page(ctx)
    assert page is ctx.windows[0]


async def test_open_page_with_a_plain_context_uses_new_page():
    class Plain:
        async def new_page(self):
            return "page"
    assert await browser_mod.open_page(Plain()) == "page"


async def test_headed_launch_hides_that_chrome(monkeypatch, tmp_path):
    hidden = []
    monkeypatch.setattr(browser_mod, "hide_chrome", lambda d: hidden.append(d) or True)
    monkeypatch.setattr(browser_mod.sys, "platform", "darwin")
    pw, starts = FakePw([]), []
    _patch(monkeypatch, pw, starts)
    await BrowserManager(tmp_path).context("naukri")
    await asyncio.sleep(0.05)
    assert hidden and set(hidden) == {tmp_path / "browser" / "naukri"}


@pytest.mark.parametrize("kwargs", [{"headless": True}, {"fit_window": True}])
async def test_headless_and_owner_tools_are_not_hidden(monkeypatch, tmp_path, kwargs):
    hidden = []
    monkeypatch.setattr(browser_mod, "hide_chrome", lambda d: hidden.append(d) or True)
    pw, starts = FakePw([]), []
    _patch(monkeypatch, pw, starts)
    await BrowserManager(tmp_path, **kwargs).context("naukri")
    assert hidden == []


async def test_hide_failure_does_not_break_the_launch(monkeypatch, tmp_path):
    def boom(d):
        raise OSError("no osascript")
    monkeypatch.setattr(browser_mod, "hide_chrome", boom)
    monkeypatch.setattr(browser_mod.sys, "platform", "darwin")
    pw, starts = FakePw([]), []
    _patch(monkeypatch, pw, starts)
    assert await BrowserManager(tmp_path).context("naukri") is not None
    for _ in range(5):
        await asyncio.sleep(0)


def test_hide_chrome_picks_only_the_main_process_of_that_profile(monkeypatch, tmp_path):
    d = tmp_path / "browser" / "naukri"
    ps = (f" 10 /Applications/Google Chrome.app/Contents/MacOS/Google Chrome --user-data-dir={d}2 --x\n"
          f" 11 /Applications/Google Chrome.app/Contents/MacOS/Google Chrome Helper --type=renderer --user-data-dir={d}\n"
          f" 12 /Applications/Google Chrome.app/Contents/MacOS/Google Chrome --flag --user-data-dir={d} --remote-debugging-pipe\n")
    calls = []

    class Done:
        def __init__(self, out=""):
            self.stdout = out

    def run(args, **k):
        calls.append(args)
        return Done(ps) if args[0] == "ps" else Done()
    monkeypatch.setattr(browser_mod.subprocess, "run", run)
    monkeypatch.setattr(browser_mod.sys, "platform", "darwin")
    assert _REAL_HIDE(d) is True
    assert calls[1][:3] == ["osascript", "-l", "JavaScript"] and "WithProcessIdentifier(12)" in calls[1][4]


async def test_every_portal_browser_keeps_its_security_sandbox(monkeypatch, tmp_path):
    """Playwright launches Chromium with --no-sandbox unless told otherwise; the robots visit arbitrary
    company sites, so the sandbox stays on (owner spotted Chrome's warning, 2026-12-15)."""
    pw = FakePw([])
    _patch(monkeypatch, pw, [])
    await BrowserManager(tmp_path).context("workday")
    assert pw.kwargs["chromium_sandbox"] is True


# A Chrome that outlived its scan (the Mac slept while it was being closed) blocks every later launch.

def _table(folder, me=100):
    chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome --flag"
    mine = f"{chrome} --user-data-dir={folder} --remote-debugging-pipe --no-startup-window"
    return [(me, 1, "python -m jobapp"), (150, me, "node playwright run-driver"), (900, 1, "python other jobapp tool"),
            (950, 900, "node playwright run-driver")], mine, chrome


def test_only_jobifys_own_leftover_chrome_counts_as_stray(monkeypatch, tmp_path):
    folder = tmp_path / "Application Support" / "naukri"
    base, mine, chrome = _table(folder)
    monkeypatch.setattr(browser_mod.os, "getpid", lambda: 100)
    rows = base + [
        (201, 150, mine),  # started by this JobiFy, then forgotten
        (202, 1, mine),  # left by a JobiFy that is gone
        (203, 950, mine),  # another JobiFy tool is using it
        (204, 201, mine + " --type=renderer"),
        (205, 1, f"{chrome} --user-data-dir={folder}"),  # a window the owner opened
        (206, 1, mine.replace("naukri", "naukri2")),
        (207, 1, chrome)]
    monkeypatch.setattr(browser_mod, "_processes", lambda: rows)
    assert browser_mod._stray_chromes(folder) == [201, 202]


def test_windows_quotes_and_missing_parents(monkeypatch, tmp_path):
    folder = r"C:\Users\A B\JobiFy\browser\naukri"
    rows = [(7, 4242, f'"C:\\Program Files\\Google\\Chrome\\chrome.exe" "--user-data-dir={folder}" --remote-debugging-pipe about:blank')]
    monkeypatch.setattr(browser_mod, "_processes", lambda: rows)
    assert browser_mod._stray_chromes(folder) == [7]


class BlockedPw(FakePw):
    """Launching fails while a stray Chrome holds the folder."""

    def __init__(self, stray):
        super().__init__([])
        self.stray = stray

    async def launch_persistent_context(self, *a, **k):
        if self.stray:
            self.launches += 1
            raise PlaywrightError("BrowserType.launch_persistent_context: Opening in existing browser session.")
        return await super().launch_persistent_context(*a, **k)


async def test_a_stray_chrome_is_closed_and_the_launch_tried_once_more(monkeypatch, tmp_path):
    stray, ended = [201], []
    pw = BlockedPw(stray)
    _patch(monkeypatch, pw, [])
    monkeypatch.setattr(browser_mod, "end_stray_chrome", lambda d: (ended.append(d.name), stray.clear())[0] is None)
    assert await BrowserManager(tmp_path).context("naukri")
    assert ended == ["naukri"] and pw.launches == 2


async def test_a_launch_that_fails_without_a_stray_is_not_repeated(monkeypatch, tmp_path):
    pw = BlockedPw([1])
    _patch(monkeypatch, pw, [])
    monkeypatch.setattr(browser_mod, "end_stray_chrome", lambda d: False)
    with pytest.raises(PlaywrightError):
        await BrowserManager(tmp_path).context("naukri")
    assert pw.launches == 1


async def test_a_chrome_that_does_not_close_after_a_hung_scan_is_ended(monkeypatch, tmp_path):
    ended = []
    _patch(monkeypatch, FakePw([FakeCtx(hang=True), FakeCtx()]), [])
    monkeypatch.setattr(browser_mod, "end_stray_chrome", lambda d: ended.append(d.name) or True)
    m = BrowserManager(tmp_path)
    for name in ("naukri", "workday"):
        await m.context(name)
        await m.drop(name, close_timeout=0.05)
    assert ended == ["naukri"]


class _Tab(_Page):
    def __init__(self, url="about:blank"):
        super().__init__()
        self.url, self.handlers = url, []

    def on(self, event, handler):
        assert event == "close"
        self.handlers.append(handler)


class TabCtx(FakeCtx):
    """A Chrome with its blank first tab, whose job tabs open and close."""

    def __init__(self, **k):
        super().__init__(**k)
        self.pages = [_Tab()]

    def open(self, url="https://jobs.example.com"):
        tab = _Tab(url)
        self.pages.append(tab)
        for h in self.handlers.get("page", []):
            h(tab)
        return tab

    def close_tab(self, tab):
        self.pages.remove(tab)
        for h in tab.handlers:
            h(tab)


async def _tab_browser(monkeypatch, tmp_path, *ctxs, idle=999.0, **kwargs):
    hidden = []
    monkeypatch.setattr(browser_mod, "hide_chrome", lambda d: hidden.append(d.name) or True)
    monkeypatch.setattr(browser_mod, "show_chrome", lambda d: hidden.append("shown") or True)
    monkeypatch.setattr(browser_mod.sys, "platform", "darwin")
    monkeypatch.setattr(browser_mod, "IDLE_CLOSE_SECONDS", idle)
    pw = FakePw(ctxs)
    _patch(monkeypatch, pw, [])
    m = BrowserManager(tmp_path, **kwargs)
    ctx = await m.context("naukri")
    await asyncio.sleep(0.05)
    hidden.clear()
    return m, ctx, pw, hidden


async def test_a_new_tab_hides_the_window_again(monkeypatch, tmp_path):
    """Opening a tab makes macOS show a hidden Chrome (seen on macOS 27)."""
    _, ctx, _, hidden = await _tab_browser(monkeypatch, tmp_path, TabCtx())
    ctx.open()
    await asyncio.sleep(0.05)
    assert "naukri" in hidden


async def test_a_window_the_owner_is_using_stays_until_their_tab_is_closed(monkeypatch, tmp_path):
    m, ctx, _, hidden = await _tab_browser(monkeypatch, tmp_path, TabCtx())
    tab = ctx.open()
    assert await m.show("naukri")
    assert hidden[-1] == "shown"
    hidden.clear()
    popup = ctx.open()
    ctx.close_tab(popup)
    await asyncio.sleep(0.05)
    assert hidden == []
    ctx.close_tab(tab)
    await asyncio.sleep(0.05)
    assert "naukri" in hidden


async def test_an_idle_chrome_is_closed_and_opened_again_when_needed(monkeypatch, tmp_path):
    m, ctx, pw, _ = await _tab_browser(monkeypatch, tmp_path, TabCtx(), TabCtx(), idle=0.1)
    tab = ctx.open()
    await asyncio.sleep(0.3)
    assert not ctx.closed  # a job is open in it
    ctx.close_tab(tab)
    await asyncio.sleep(0.02)
    assert not ctx.closed  # the next job may follow at once
    await asyncio.sleep(0.4)
    assert ctx.closed
    assert await m.context("naukri") is not ctx and pw.launches == 2


async def test_asking_for_the_browser_again_puts_the_idle_close_off(monkeypatch, tmp_path):
    m, ctx, _, _ = await _tab_browser(monkeypatch, tmp_path, TabCtx(), idle=0.2)
    for _ in range(6):
        assert await m.context("naukri") is ctx
        await asyncio.sleep(0.08)
    assert not ctx.closed


async def test_an_idle_chrome_that_will_not_close_is_ended(monkeypatch, tmp_path):
    ended = []
    monkeypatch.setattr(browser_mod, "end_stray_chrome", lambda d: ended.append(d.name) or True)
    monkeypatch.setattr(browser_mod, "CLOSE_TIMEOUT_SECONDS", 0.02)
    m, _, _, _ = await _tab_browser(monkeypatch, tmp_path, TabCtx(hang=True), idle=0.05)
    await asyncio.sleep(0.3)
    assert ended == ["naukri"]
    await m.close()


async def test_the_owners_own_tools_are_never_closed_for_being_idle(monkeypatch, tmp_path):
    _, ctx, _, _ = await _tab_browser(monkeypatch, tmp_path, TabCtx(), idle=0.02, fit_window=True)
    await asyncio.sleep(0.15)
    assert not ctx.closed

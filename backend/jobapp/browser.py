from __future__ import annotations

import asyncio
import logging
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from playwright.async_api import Browser, BrowserContext, Error as PlaywrightError, Page, Playwright, async_playwright

CLOSE_TIMEOUT_SECONDS = 10
LAUNCH_HIDE_SECONDS = 4.0  # from before the launch until its window has settled
TAB_HIDE_SECONDS = 1.5  # macOS shows a hidden Chrome again when a tab opens in it
IDLE_CLOSE_SECONDS = 5 * 60  # a Chrome with no job open for this long is closed; the next job opens it again
STRAY_EXIT_SECONDS = 8  # a leftover Chrome gets this long to save and quit before it is ended
log = logging.getLogger(__name__)


def _runs_on(cmd: str, user_data_dir: Path | str) -> bool:
    """This command line is the main process of the Chrome on this folder (whose path may hold spaces)."""
    cmd = f" {cmd.replace(chr(34), '')} "
    return f" --user-data-dir={user_data_dir} " in cmd and " --type=" not in cmd


def _processes() -> list[tuple[int, int, str]]:
    """Every process as (id, parent's id, command line)."""
    if sys.platform == "win32":
        script = ("Get-CimInstance Win32_Process | ForEach-Object "
                  "{ '{0} {1} {2}' -f $_.ProcessId, $_.ParentProcessId, $_.CommandLine }")
        cmd = ["powershell", "-NoProfile", "-NonInteractive", "-Command", script]
        out = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=30,
                             creationflags=subprocess.CREATE_NO_WINDOW).stdout
    else:
        out = subprocess.run(["ps", "-axo", "pid=,ppid=,command="], capture_output=True, text=True, errors="replace",
                             timeout=5).stdout
    rows = [line.split(None, 2) for line in out.splitlines()]
    return [(int(r[0]), int(r[1]), r[2]) for r in rows if len(r) == 3 and r[0].isdigit() and r[1].isdigit()]


def _stray_chromes(user_data_dir: Path | str) -> list[int]:
    """Automation Chromes on this folder that this JobiFy started, or that a JobiFy left behind when it ended.
    Never a window the owner opened (no automation pipe), nor one another running JobiFy tool is using."""
    rows = _processes()
    parent = {pid: ppid for pid, ppid, _ in rows}
    return [pid for pid, ppid, cmd in rows
            if _runs_on(cmd, user_data_dir) and "--remote-debugging-pipe" in cmd
            and (ppid <= 1 or ppid not in parent or parent[ppid] == os.getpid())]


def end_stray_chrome(user_data_dir: Path) -> bool:
    """End the leftover Chromes on this folder, so a new one can start. True when there was one and it is gone."""
    pids = _stray_chromes(user_data_dir)
    if not pids:
        return False
    for step in ("ask", "force"):
        for pid in pids:
            try:
                if sys.platform == "win32":
                    subprocess.run(["taskkill", "/PID", str(pid), "/T", *(["/F"] if step == "force" else [])],
                                   capture_output=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
                else:
                    os.kill(pid, signal.SIGTERM if step == "ask" else signal.SIGKILL)
            except (OSError, subprocess.SubprocessError):
                pass
        until = time.monotonic() + STRAY_EXIT_SECONDS
        while time.monotonic() < until:
            time.sleep(0.5)
            pids = _stray_chromes(user_data_dir)
            if not pids:
                return True
    return False


def hide_chrome(user_data_dir: Path) -> bool:
    """Hide the automation Chrome running on this profile (macOS), handing the screen back to whatever
    the owner was using. Only that Chrome process: the owner's own Chrome is a separate process and is
    left alone. Hidden windows keep rendering (the launch flags keep occluded windows running)."""
    if sys.platform != "darwin":
        return False
    out = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True, timeout=5).stdout
    for line in out.splitlines():
        pid, _, cmd = line.strip().partition(" ")
        if _runs_on(cmd, user_data_dir) and pid.isdigit():
            # For a moment, not once: the window may be on its way back.
            script = (f'ObjC.import("AppKit"); var end = Date.now() + 400; while (Date.now() < end) {{ '
                      f'var a = $.NSRunningApplication.runningApplicationWithProcessIdentifier({int(pid)}); '
                      f'if (!a.isNil() && !a.hidden) a.hide; $.NSThread.sleepForTimeInterval(0.03); }}')
            subprocess.run(["osascript", "-l", "JavaScript", "-e", script], capture_output=True, timeout=5)
            return True
    return False


def show_chrome(user_data_dir: Path) -> bool:
    """Un-hide the automation Chrome running on this profile and bring it in front of other apps (macOS),
    so the owner can use the real window (a sign-in check that needs press-and-hold or a drag). Only that
    Chrome process; the owner's own Chrome is left alone."""
    if sys.platform != "darwin":
        return False
    out = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True, timeout=5).stdout
    for line in out.splitlines():
        pid, _, cmd = line.strip().partition(" ")
        if _runs_on(cmd, user_data_dir) and pid.isdigit():
            # 2 = NSApplicationActivateIgnoringOtherApps
            script = (f'ObjC.import("AppKit"); var a = $.NSRunningApplication'
                      f'.runningApplicationWithProcessIdentifier({int(pid)}); if (a && !a.isNil()) {{ a.unhide; a.activateWithOptions(2); }}')
            subprocess.run(["osascript", "-l", "JavaScript", "-e", script], capture_output=True, timeout=5)
            return True
    return False


async def open_page(ctx: BrowserContext) -> Page:
    """A new page for automation that does not bring Chrome to the front.

    ctx.new_page() opens a new window, and macOS then activates Chrome over whatever the owner is
    using. A tab created in the background of an existing window does not (it still reports itself
    visible and focused to the page, so sites behave the same). One window is kept open as the anchor:
    callers close only the tabs they get here."""
    if not hasattr(ctx, "new_cdp_session"):
        return await ctx.new_page()  # test fakes
    anchor = next((p for p in ctx.pages if not p.is_closed()), None)
    if anchor is None:
        anchor = await ctx.new_page()  # one window (Chrome comes forward once); never closed by callers
    try:
        cdp = await ctx.new_cdp_session(anchor)
        try:
            target = (await cdp.send("Target.getTargetInfo")).get("targetInfo", {})
            params = {"url": "about:blank", "background": True}
            if target.get("browserContextId"):
                params["browserContextId"] = target["browserContextId"]  # this context, not Chrome's default
            async with ctx.expect_page(timeout=10_000) as info:
                await cdp.send("Target.createTarget", params)
            return await info.value
        finally:
            await cdp.detach()
    except Exception as e:
        log.warning("background tab failed (%s); opening a window instead", type(e).__name__)
        return await ctx.new_page()


class BrowserManager:
    """Lazily starts Playwright and keeps one persistent Chrome context per portal."""

    def __init__(self, data_dir: Path, headless: bool = False, fit_window: bool = False) -> None:
        self._data_dir = Path(data_dir)
        self._headless = headless
        self._fit_window = fit_window and not headless
        self._pw: Playwright | None = None
        self._contexts: dict[str, BrowserContext] = {}
        self._lock = asyncio.Lock()
        self._render: Browser | None = None
        self._hiding: dict[str, asyncio.Task] = {}
        self._shown: set[str] = set()  # windows the owner is working in: never hidden, never closed as idle
        self._used: dict[str, float] = {}  # portal -> when its Chrome was last asked for or a tab opened or closed
        self._idle: dict[str, asyncio.Task] = {}

    async def context(self, portal: str) -> BrowserContext:
        async with self._lock:
            self._used[portal] = time.monotonic()
            if portal in self._contexts:
                return self._contexts[portal]
            if self._pw is None:
                self._pw = await async_playwright().start()
            user_data_dir = self._data_dir / "browser" / portal
            user_data_dir.mkdir(parents=True, exist_ok=True)
            # Owner-driven headed tools (login, recorders, probes) pass fit_window so the page fills the
            # real window and nothing (e.g. the chat's Save button) is cut off. Everything else, the app
            # included, keeps the fixed size.
            screen = {"no_viewport": True} if self._fit_window else {"viewport": {"width": 1366, "height": 860}}
            options = dict(
                channel="chrome",
                # Playwright turns Chrome's sandbox off unless asked; the robots open arbitrary company sites.
                chromium_sandbox=True,
                headless=self._headless,
                **screen,
                # Take over streams the tab to the phone while the window may sit behind others: keep the
                # renderer running when occluded or backgrounded, or the screencast would freeze.
                args=["--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding"],
                locale="en-IN",
                timezone_id="Asia/Kolkata",
                # Managed Macs force-install a security extension and kill Chrome
                # if extensions are disabled, so keep Chrome's extension support on.
                ignore_default_args=[
                    "--disable-extensions",
                    "--disable-component-extensions-with-background-pages",
                ],
            )
            self._shown.discard(portal)
            self._keep_hidden(portal, LAUNCH_HIDE_SECONDS)
            try:
                ctx = await self._pw.chromium.launch_persistent_context(str(user_data_dir), **options)
            except PlaywrightError:
                # A Chrome that outlived its scan still holds this folder and would block every launch from now on.
                if not await self._end_stray(portal):
                    raise
                ctx = await self._pw.chromium.launch_persistent_context(str(user_data_dir), **options)
            # Forget the context when its window is closed or Chrome dies, so the next
            # call relaunches instead of handing out a dead context.
            ctx.on("close", lambda _: self._forget(portal, ctx))
            self._contexts[portal] = ctx
            if not self._fit_window:  # the owner's own tools stay open and visible
                ctx.on("page", lambda page: self._tab_opened(portal, ctx, page))
                self._idle[portal] = asyncio.create_task(self._close_when_idle(portal, ctx))
            return ctx

    async def _end_stray(self, portal: str) -> bool:
        try:
            ended = await asyncio.to_thread(end_stray_chrome, self._data_dir / "browser" / portal)
        except Exception as e:
            log.warning("could not look for a leftover %s Chrome (%s)", portal, type(e).__name__)
            return False
        if ended:
            log.warning("closed a leftover %s Chrome that blocked new ones", portal)
        return ended

    @staticmethod
    def _tabs(ctx: BrowserContext) -> list[Page]:
        return [p for p in getattr(ctx, "pages", []) if not p.is_closed()]

    def _in_use(self, ctx: BrowserContext) -> bool:
        """A job or the owner has a page open, beside the blank first tab."""
        tabs = self._tabs(ctx)
        return len(tabs) > 1 or any(p.url not in ("", "about:blank") for p in tabs)

    def _tab_opened(self, portal: str, ctx: BrowserContext, page: Page) -> None:
        self._used[portal] = time.monotonic()
        page.on("close", lambda _: self._tab_closed(portal, ctx))
        self._keep_hidden(portal, TAB_HIDE_SECONDS)

    def _tab_closed(self, portal: str, ctx: BrowserContext) -> None:
        self._used[portal] = time.monotonic()
        if portal in self._shown and self._contexts.get(portal) is ctx and not self._in_use(ctx):
            self._shown.discard(portal)  # the owner is done with it
            self._keep_hidden(portal, TAB_HIDE_SECONDS)

    def _keep_hidden(self, portal: str, seconds: float) -> None:
        """Keep this Chrome out of sight for the next moments (macOS only; elsewhere there is no hiding)."""
        if self._headless or self._fit_window or portal in self._shown or sys.platform != "darwin":
            return
        old = self._hiding.get(portal)
        if old is not None and not old.done():
            old.cancel()
        self._hiding[portal] = asyncio.create_task(self._hide_for(portal, seconds))

    async def _hide_for(self, portal: str, seconds: float) -> None:
        until = time.monotonic() + seconds
        try:
            while time.monotonic() < until and portal not in self._shown:
                if not await asyncio.to_thread(hide_chrome, self._data_dir / "browser" / portal):
                    await asyncio.sleep(0.05)  # not started yet
        except Exception as e:
            log.warning("could not hide the %s Chrome window (%s)", portal, type(e).__name__)

    async def _close_when_idle(self, portal: str, ctx: BrowserContext) -> None:
        while True:
            await asyncio.sleep(max(self._used[portal] + IDLE_CLOSE_SECONDS - time.monotonic(), 0.01))
            async with self._lock:
                if self._contexts.get(portal) is not ctx:
                    return
                if self._in_use(ctx):
                    self._used[portal] = time.monotonic()
                    continue
                if time.monotonic() - self._used[portal] < IDLE_CLOSE_SECONDS:
                    continue
                del self._contexts[portal]  # the lock is held until it is gone: the next one uses the same folder
                self._shown.discard(portal)
                try:
                    await asyncio.wait_for(ctx.close(), timeout=CLOSE_TIMEOUT_SECONDS)
                    log.info("closed the idle %s Chrome", portal)
                except Exception as e:
                    log.warning("the idle %s Chrome did not close (%s)", portal, type(e).__name__)
                    await self._end_stray(portal)
                return

    async def show(self, portal: str) -> bool:
        """Bring the portal's own Chrome window into view on the Mac, until the owner's page in it is closed."""
        if self._headless:
            return False
        self._shown.add(portal)
        hiding = self._hiding.get(portal)
        if hiding is not None:
            await asyncio.wait({hiding}, timeout=3)  # it stops by itself now, so it can't hide the window after this
        try:
            return await asyncio.to_thread(show_chrome, self._data_dir / "browser" / portal)
        except Exception as e:
            log.warning("could not show the %s Chrome window (%s)", portal, type(e).__name__)
            return False

    async def hide(self, portal: str) -> bool:
        """Put the portal's Chrome window out of sight again after `show`."""
        if self._headless:
            return False
        self._shown.discard(portal)
        return await asyncio.to_thread(hide_chrome, self._data_dir / "browser" / portal)

    async def render_browser(self) -> Browser:
        """A headless Chrome with no profile, for rendering resume PDFs (separate from every portal context)."""
        async with self._lock:
            if self._render is not None and self._render.is_connected():
                return self._render
            if self._pw is None:
                self._pw = await async_playwright().start()
            self._render = await self._pw.chromium.launch(channel="chrome", headless=True, chromium_sandbox=True)
            return self._render

    def _forget(self, portal: str, ctx: BrowserContext) -> None:
        if self._contexts.get(portal) is ctx:
            del self._contexts[portal]
            self._shown.discard(portal)

    async def drop(self, portal: str, close_timeout: float = CLOSE_TIMEOUT_SECONDS) -> None:
        """Forget the portal's context and try to close it (e.g. after a hung scan)."""
        async with self._lock:
            ctx = self._contexts.pop(portal, None)
        if ctx is None:
            return
        try:
            await asyncio.wait_for(ctx.close(), timeout=close_timeout)
        except Exception as e:  # e.g. the Mac fell asleep meanwhile: that Chrome would block the next launch
            log.warning("the %s Chrome did not close (%s)", portal, type(e).__name__)
            async with self._lock:
                if portal not in self._contexts:
                    await self._end_stray(portal)

    async def close(self) -> None:
        async with self._lock:
            for task in (*self._idle.values(), *self._hiding.values()):
                task.cancel()
            contexts, pw, render = list(self._contexts.values()), self._pw, self._render
            self._render = None
            self._contexts.clear()
            self._pw = None
            try:
                if render is not None:
                    try:
                        await render.close()
                    except Exception:
                        pass
                for ctx in contexts:
                    try:
                        await ctx.close()
                    except Exception:
                        pass
            finally:
                if pw is not None:
                    await pw.stop()

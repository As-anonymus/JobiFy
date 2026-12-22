"""Take over: the owner finishes a stuck application from the phone through a live view of the app's
browser tab.

A `TakeoverSession` is handed the page by the portal adapter (`hand_over`), streams it as CDP screencast
frames, relays the owner's taps, text, keys and scrolling back as CDP input, and ends on done, cancel
or 15 idle minutes. Privacy: nothing the owner types is logged and frames are never stored.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, Awaitable, Literal
from urllib.parse import urlparse

from .portals.base import SUBMIT_UNCONFIRMED, ApplyResult, apply_portal, can_queue

log = logging.getLogger(__name__)

TAKEOVER_PORTALS = ("naukri", "workday", "linkedin", "greenhouse")
ELIGIBLE_STATUSES = ("needs_answer", "failed")

# Host allowlist per portal: the domain and its subdomains.
ALLOWED_DOMAINS: dict[str, tuple[str, ...]] = {
    "naukri": ("naukri.com",),
    "workday": ("myworkdayjobs.com", "myworkday.com", "workday.com"),
    "linkedin": ("linkedin.com",),
    "greenhouse": ("greenhouse.io",),
    "instahyre": ("instahyre.com",),  # sign-in from the phone only
}

# Company-site take over: hiring platforms always allowed (subdomains included), plus the job's own site.
SITE_PORTAL = "sites"
SITE_ATS_DOMAINS: tuple[str, ...] = (
    "greenhouse.io", "lever.co", "smartrecruiters.com", "icims.com", "successfactors.com", "successfactors.eu",
    "sapsf.com", "taleo.net", "oraclecloud.com", "darwinbox.in", "darwinbox.com", "myworkdayjobs.com",
    "myworkday.com", "ashbyhq.com", "workable.com", "bamboohr.com", "jobvite.com", "zohorecruit.com",
    "zohorecruit.in", "freshteam.com", "keka.com", "phenompeople.com", "avature.net", "recruitee.com",
    "teamtailor.com", "personio.de", "personio.com")
PUBLIC_SUFFIXES = frozenset({"co.in", "co.uk", "com.au", "org.in", "net.in", "ac.in", "gov.in",
                             "com", "in", "org", "net"})
SECOND_LEVEL = frozenset({"co", "com", "org", "net", "ac", "gov", "edu", "gen", "firm", "ind", "nic", "res",
                          "ltd", "plc", "or", "ne", "go"})
SHARED_HOSTING = ("github.io", "gitlab.io", "herokuapp.com", "vercel.app", "netlify.app", "pages.dev", "web.app",
                  "firebaseapp.com", "azurewebsites.net", "cloudfront.net", "amazonaws.com", "blogspot.com",
                  "wordpress.com", "wixsite.com", "notion.site")
RESUME_ATTACHED = "Resume attached"
RESUME_MISSING = "Resume file not found"

IDLE_TIMEOUT_S = 15 * 60
IDLE_WARNING_S = 13 * 60
WINDOW_IDLE_S = 60 * 60.0  # in the real Chrome window nothing tells us the owner is typing, only that the page changes
WINDOW_MAX_S = 4 * 60 * 60.0  # a page that never stops moving must not hold the site forever
GRACE_S = 30.0  # a dropped socket may reconnect (phone locked) within this long
WINDOW_SETTLE_S = 0.4  # Chrome resizes its window with a short animation
FPS = 2.0
JPEG_QUALITY = 60
MAX_WIDTH = 1280
VIEWPORT = {"width": 1280, "height": 900}
MAX_TEXT = 2000
POPUP_LOAD_MS = 10_000
MAX_WHEEL = 10_000.0
CHALLENGE_REASON = "A verification (CAPTCHA, OTP or security check) needs you"
NO_CONFIRMATION_NOTE = "Finished by hand, but no confirmation was seen \u2014 check the portal"

KEYS: dict[str, tuple[str, int, str | None]] = {  # key -> (code, windowsVirtualKeyCode, text)
    "Enter": ("Enter", 13, "\r"),
    "Backspace": ("Backspace", 8, None),
    "Tab": ("Tab", 9, None),
    "Escape": ("Escape", 27, None),
    "ArrowUp": ("ArrowUp", 38, None),
    "ArrowDown": ("ArrowDown", 40, None),
    "ArrowLeft": ("ArrowLeft", 37, None),
    "ArrowRight": ("ArrowRight", 39, None),
}

def host_of(url: str) -> str:
    return (urlparse(url or "").hostname or "").lower()


def site_hosts(url: str) -> set[str]:
    """The job link's host and, with three or more labels and a non-public-suffix parent, that parent domain."""
    host = host_of(url)
    if not host:
        return set()
    hosts = {host}
    labels = host.split(".")
    if all(l.isdigit() for l in labels) or ":" in host:
        return hosts  # an IP address has no parent domain
    need = 4 if len(labels[-1]) == 2 and labels[-2] in SECOND_LEVEL else 3
    if len(labels) >= need:
        parent = ".".join(labels[1:])
        shared = any(parent == d or parent.endswith("." + d) for d in SHARED_HOSTING)
        if parent not in PUBLIC_SUFFIXES and not shared:
            hosts.add(parent)
    return hosts


def host_allowed(portal: str, url: str, extra: frozenset[str] | set[str] = frozenset()) -> bool:
    """`extra`: further domains (each with its subdomains), e.g. a site session's own hosts."""
    if (url or "").strip() in ("", "about:blank"):
        return True
    if urlparse(url).scheme not in ("http", "https"):
        return False
    host = host_of(url)
    domains = (*ALLOWED_DOMAINS.get(portal, ()), *(SITE_ATS_DOMAINS if portal == SITE_PORTAL else ()), *extra)
    return any(host == d or host.endswith("." + d) for d in domains)


def site_takeover_eligible(app) -> bool:
    """A matched company-site job (Naukri, LinkedIn, careers, posts): never LinkedIn's own pages, never a
    form or mail invite."""
    job = app.job
    if app.status != "matched" or getattr(job, "external_kind", None) != "other":
        return False
    if getattr(job, "invite_kind", None) in ("form", "mail"):
        return False
    url = job.external_url or ""
    if urlparse(url).scheme not in ("http", "https"):
        return False
    host = host_of(url)
    return bool(host) and not (host == "linkedin.com" or host.endswith(".linkedin.com"))


def takeover_eligible(app) -> bool:
    """needs_answer, or failed (never a Submit that may already have gone out), on a portal with an adapter."""
    job = app.job
    if app.status not in ELIGIBLE_STATUSES or getattr(job, "invite_kind", None) in ("form", "mail"):
        return False
    if app.status == "failed" and (app.last_error or "").startswith(("Submitted", SUBMIT_UNCONFIRMED)):
        return False
    return apply_portal(job) in TAKEOVER_PORTALS and can_queue(job)


class TakeoverSession:
    def __init__(self, app_id: int, portal: str, *, prior_status: str = "needs_answer",
                 idle_timeout: float = IDLE_TIMEOUT_S, warn_after: float = IDLE_WARNING_S,
                 fps: float = FPS, grace: float = GRACE_S,
                 on_abandon: Callable[[], None] | None = None, site: bool = False,
                 allowed_hosts: set[str] | None = None, resume_path: Path | None = None,
                 url: str | None = None) -> None:
        self.app_id, self.portal, self.prior_status = app_id, portal, prior_status
        self.site, self.resume_path = site, resume_path
        self.allowed_hosts: set[str] = set(allowed_hosts or ())  # a site session's own hosts + owner-allowed ones
        self.idle_timeout, self.warn_after, self.fps, self.grace = idle_timeout, warn_after, fps, grace
        self.on_abandon = on_abandon
        self.state: str = "waiting"
        self.host: str | None = None
        self.ended = False
        self.reason: str | None = None
        self.resumed = False  # loop guard: one resume after "I'm done", then never a second hand-over
        self._spent: str | None = None
        self.stop_requested = False  # cancel arrived while nothing was handed over: the adapter task is cancelled
        self.handed_over = False  # the owner has driven the page at some point (never store a capture of it)
        self._task: asyncio.Task | None = None
        self._submitting = 0
        self._size = (VIEWPORT["width"], VIEWPORT["height"])
        self._outcome: asyncio.Future[str] | None = None
        self._subscribers: list[asyncio.Queue] = []
        self._watched: list[Any] = []  # asyncio.Timeout objects to push back by the time spent handed over
        self._after: list[Callable[[float], None]] = []
        self._page = None
        self._current = None  # the page being streamed (the main page, or an allowed popup)
        self._cdp = None
        self._latest: tuple[str, int, int] | None = None
        self._fresh = False
        self._last_input = 0.0
        self._tasks: set[asyncio.Task] = set()
        self._grace_task: asyncio.Task | None = None
        self._ctx_listener = None
        self._chooser_pages: list[Any] = []
        self.mac_screen = False  # the owner works on the Mac's own screen (Screen Sharing), not the live view
        # A job finished outside the live view: "window" (the robot's Chrome window, full size) or "phone" (the
        # owner's own browser; `url` is the company page, for a company-site job).
        self.where: str | None = None
        self.filler = None  # a company-site job: fills the form when the owner presses it (site_fill.SiteFiller)
        self.url = url
        self.page_closed = False
        self._browser = None
        self._window_until = 0.0
        self._fitting = asyncio.Lock()
        self._window: tuple[int, dict] | None = None  # (window id, its size) the page was last fitted to

    # -- adapter side ------------------------------------------------------------------------------

    def watch(self, timeout_obj) -> None:
        """An asyncio.Timeout whose deadline must not run while the owner drives."""
        self._watched.append(timeout_obj)

    def after_handover(self, fn: Callable[[float], None]) -> None:
        """Called with the seconds spent handed over (for deadlines kept as loop times)."""
        self._after.append(fn)

    def bind_task(self, task: asyncio.Task | None) -> None:
        """The task running the adapter: an owner's Cancel while nothing is handed over cancels it."""
        self._task = task

    async def hand_over(self, page) -> Literal["done", "cancel", "timeout", "guard"]:
        """Block with the page open until the owner is done, cancels, or goes idle. "guard": a second
        hand-over after a resume is refused (the caller returns its result as it is)."""
        if self.stop_requested:
            return "cancel"
        if self.resumed:
            return "guard"
        if self._spent is not None:
            return self._spent  # type: ignore[return-value]  # cancelled / timed out: never handed over again
        loop = asyncio.get_running_loop()
        if self.ended:
            return "cancel"
        started = loop.time()
        self.handed_over = True
        self._outcome = loop.create_future()
        self._page = self._current = page
        self._last_input = started
        self._set_state("live")
        paused = self._pause_deadlines(loop.time())
        original = None
        watchdog = loop.create_task(self._watch_idle())
        pump = loop.create_task(self._pump())
        try:
            original = getattr(page, "viewport_size", None)
            try:
                await page.set_viewport_size(VIEWPORT)
            except Exception:
                log.warning("take over %s: could not set the viewport", self.app_id)
            await self._start_stream(page)
            if self.site:
                self._listen_chooser(page)
            self._ctx_listener = self._on_popup
            try:
                page.context.on("page", self._ctx_listener)
            except Exception:
                self._ctx_listener = None
            outcome = await self._outcome
        finally:
            for t in (watchdog, pump):
                t.cancel()
            if self._browser is not None:  # back out of the owner's way; the robot carries on out of sight
                try:
                    await self._browser.hide(self.portal)
                except Exception:
                    pass
            await self._stop_stream()
            if self._ctx_listener is not None:
                try:
                    page.context.remove_listener("page", self._ctx_listener)
                except Exception:
                    pass
            for pg in self._chooser_pages:
                try:
                    pg.remove_listener("filechooser", self._on_filechooser)
                except Exception:
                    pass
            self._chooser_pages.clear()
            if original:
                try:
                    await page.set_viewport_size(original)
                except Exception:
                    pass
            elapsed = loop.time() - started
            for tm, remaining in paused:
                try:
                    tm.reschedule(loop.time() + remaining)
                except Exception:
                    pass
            for fn in self._after:
                try:
                    fn(elapsed)
                except Exception:
                    pass
            self._outcome = None
            if not self.ended:
                self._set_state("waiting")  # the adapter is working again: the phone is not "live"
        if outcome == "done":
            self.resumed = True
        else:
            self._spent = outcome
        self.reason = outcome
        return outcome  # type: ignore[return-value]

    def _pause_deadlines(self, now: float) -> list[tuple[Any, float]]:
        """Stop the adapter's deadlines for as long as the owner drives; each gets its remaining time back."""
        paused = []
        for tm in self._watched:
            try:
                when = tm.when()
                if when is not None and not tm.expired():
                    paused.append((tm, max(0.0, when - now)))
                    tm.reschedule(None)
            except Exception:
                pass
        return paused

    # -- owner side ----------------------------------------------------------------------------------

    def done(self) -> None:
        self._finish("done")

    def cancel(self) -> None:
        """Handed over: end the hand-over. Otherwise the adapter is driving the page itself (filling steps,
        or resuming after Done): stop it now, so nothing is submitted after the owner cancelled."""
        if self._outcome is not None:
            self._finish("cancel")
            return
        if self.ended or self.stop_requested:
            return
        if self._submitting:
            return  # a final Submit (and its confirmation wait) is in flight: it finishes and is recorded
        self.stop_requested = True
        self.reason = "cancel"
        if self._task is not None and not self._task.done():
            self._task.cancel()

    @contextlib.asynccontextmanager
    async def submitting(self):
        """Wrap the final Submit click and the confirmation wait: a Cancel arriving meanwhile is moot,
        because cutting it off would lose (or mis-record) an application that may already have gone out."""
        self._submitting += 1
        try:
            yield
        finally:
            self._submitting -= 1

    @property
    def is_live(self) -> bool:
        return self._outcome is not None and not self.ended

    def _finish(self, outcome: str) -> None:
        if self._outcome is not None and not self._outcome.done():
            self._outcome.set_result(outcome)

    async def use_mac_screen(self) -> None:
        """The owner signs in on the Mac's own screen through Screen Sharing (real touch, so press-and-hold
        and drag checks work). The phone's live view may close meanwhile: the session no longer ends when
        nobody watches it, the idle clock restarts, and the tab is brought to the front of its window."""
        self.mac_screen = True
        if self._grace_task is not None:
            self._grace_task.cancel()
            self._grace_task = None
        self.touch()
        page = self._current or self._page
        if page is not None:
            try:
                await page.bring_to_front()
            except Exception:
                pass

    async def open_window(self, browser) -> None:
        """The owner finishes this job in the robot's real Chrome window instead of the live view: full size, in
        front, with the resume still attached when the page asks for a file."""
        page = self._current or self._page
        if not self.is_live or page is None or page.is_closed():
            raise RuntimeError("the page is not open")
        self._leave_live_view("window")
        self._browser = browser
        for pg in {page, self._page}:
            if pg not in self._chooser_pages:
                self._listen_chooser(pg)
        await browser.show(self.portal)
        await self.use_mac_screen()
        await self._add_bar(page)
        try:
            await self._fit(page, front=True)
        except Exception as e:
            log.warning("take over %s: sizing the window failed (%s)", self.app_id, type(e).__name__)

    async def _add_bar(self, page) -> None:
        """The JobiFy bar ("Fill this page") on a company's page in the real window."""
        if self.filler is None or self.where != "window":
            return
        try:
            await self.filler.attach(page)
        except Exception as e:  # the owner can still fill it by hand, or from the app
            log.warning("take over %s: adding the fill bar failed (%s)", self.app_id, type(e).__name__)

    async def fill(self) -> dict:
        """Fill the page now showing, on the owner's press in the app."""
        page = self._current or self._page
        if self.filler is None or not self.is_live or self.where == "phone" or page is None or page.is_closed():
            raise RuntimeError("the page is not open")
        self.touch()
        return await self.filler.fill(page)

    async def use_own_browser(self) -> None:
        """The owner opened the company's page in their own browser and comes back to say how it went."""
        self._leave_live_view("phone")
        await self.use_mac_screen()

    def _leave_live_view(self, where: str) -> None:
        self.where = where
        now = asyncio.get_running_loop().time()
        self._window_until = now + WINDOW_MAX_S
        self.idle_timeout, self.warn_after = WINDOW_IDLE_S, WINDOW_IDLE_S - 120
        self.state, self.host = "live", None
        self._publish(self._state_msg())

    async def _fit(self, page, front: bool = False) -> None:
        async with self._fitting:
            await self._fit_now(page, front)

    async def _fit_now(self, page, front: bool) -> None:
        """Make the page as large as its real window. The robot's pages have a fixed size, which Chrome puts
        back on every new site, so the size is set (never cleared) and set again when the window changes."""
        cdp = await page.context.new_cdp_session(page)
        try:
            win = await cdp.send("Browser.getWindowForTarget")
            wid, bounds = win["windowId"], win["bounds"]
            if not front and self._window == (wid, bounds):
                return
            # Our own empty override, dropped again by the detach below: the page then shows its true size.
            await cdp.send("Emulation.setDeviceMetricsOverride",
                           {"width": 0, "height": 0, "deviceScaleFactor": 0, "mobile": False})
            if front:
                if sys.platform.startswith("win"):  # Windows lets Chrome bring its own window forward
                    await cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"windowState": "minimized"}})
                await cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"windowState": "normal"}})
                area = await page.evaluate("[screen.availLeft, screen.availTop, screen.availWidth, screen.availHeight]")
                await cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": dict(
                    zip(("left", "top", "width", "height"), map(int, area), strict=True))})
        finally:
            await cdp.detach()
        await asyncio.sleep(WINDOW_SETTLE_S)
        width, height = await page.evaluate("[innerWidth, innerHeight]")
        cdp = await page.context.new_cdp_session(page)
        try:
            real = {k: v for k, v in (await cdp.send("Browser.getWindowForTarget"))["bounds"].items()
                    if k != "windowState"}
            if win["bounds"].get("windowState") == "maximized" and not front and sys.platform.startswith("win"):
                real = {"windowState": "maximized"}
            if width > 0 and height > 0:
                await page.set_viewport_size({"width": width, "height": height})
                # Playwright sizes the window by its own guess of Chrome's bars: put the real size back.
                await cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": real})
                await asyncio.sleep(WINDOW_SETTLE_S)
            self._window = (wid, (await cdp.send("Browser.getWindowForTarget"))["bounds"])
        finally:
            await cdp.detach()

    async def _follow_window(self) -> None:
        """While the owner works in the window: keep the page fitted, and notice a page they closed."""
        page = self._current
        if page is None:
            return
        if page.is_closed():
            if page is not self._page and not self._page.is_closed():
                await self._follow(self._page)
            elif not self.page_closed:
                self.page_closed = True
                self._publish(self._state_msg())
            return
        try:
            await self._fit(page)
        except Exception:
            log.debug("take over %s: following the window failed", self.app_id)

    def touch(self) -> None:
        self._last_input = asyncio.get_running_loop().time()
        if self.state == "warning":
            self._set_state("live")

    # -- stream out ----------------------------------------------------------------------------------

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=8)
        self._subscribers.append(q)
        if self._grace_task is not None:
            self._grace_task.cancel()
            self._grace_task = None
        q.put_nowait(self._state_msg())
        if self._latest is not None and self.state in ("live", "warning"):
            q.put_nowait(self._frame_msg())
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        if q in self._subscribers:
            self._subscribers.remove(q)
        if not self._subscribers:
            self.arm_abandon()

    def arm_abandon(self) -> None:
        """Nobody is watching: end the session after the grace period unless the phone comes back."""
        if self.ended or self.on_abandon is None or self.mac_screen:
            return
        if self._grace_task is not None:
            self._grace_task.cancel()
        self._grace_task = asyncio.get_running_loop().create_task(self._abandon_after_grace())

    async def _abandon_after_grace(self) -> None:
        await asyncio.sleep(self.grace)
        if not self._subscribers and not self.ended and not self.mac_screen and self.on_abandon is not None:
            self.on_abandon()

    def _state_msg(self) -> dict:
        msg: dict = {"type": "state", "state": self.state}
        if self.where:
            msg["where"] = self.where
            if self.page_closed:
                msg["closed"] = True
        if self.url:
            msg["url"] = self.url
        if self.site:
            msg["site"] = True
        if self.state == "offhost":
            if self.host:
                msg["host"] = self.host
            if self.site:
                msg["can_allow"] = True
        return msg

    def _frame_msg(self) -> dict:
        data, w, h = self._latest  # type: ignore[misc]
        return {"type": "frame", "data": data, "w": w, "h": h}

    def _publish(self, msg: dict) -> None:
        for q in self._subscribers:
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            q.put_nowait(msg)

    def _set_state(self, state: str, host: str | None = None) -> None:
        if state == self.state and host == self.host:
            return
        self.state, self.host = state, host
        self._publish(self._state_msg())

    def close(self, status: str, reason: str | None = None) -> None:
        """The session is over; tell every listener the application's new status."""
        if self.ended:
            return
        self.ended = True
        self.reason = reason or self.reason or "done"
        self.state = "ended"
        ended = {"type": "state", "state": "ended", "reason": self.reason, "status": status}
        if self.site:
            ended["site"] = True
        self._publish(ended)
        if self._grace_task is not None:
            self._grace_task.cancel()
        for t in list(self._tasks):
            t.cancel()

    # -- timers --------------------------------------------------------------------------------------

    async def _watch_idle(self) -> None:
        loop = asyncio.get_running_loop()
        tick = max(0.01, min(1.0, self.idle_timeout / 20))
        while True:
            await asyncio.sleep(tick)
            idle = loop.time() - self._last_input
            if idle >= self.idle_timeout or (self.where and loop.time() >= self._window_until):
                self._finish("timeout")
                return
            if idle >= self.warn_after and self.state == "live":
                self._set_state("warning")

    async def _pump(self) -> None:
        """~2 fps: follow the allowlist and send the newest frame (CDP sends frames only on change)."""
        while True:
            await asyncio.sleep(1.0 / self.fps)
            if self.where:
                if self.where == "window":
                    await self._follow_window()
                continue  # no live view: nothing to stream, and the owner sees for themselves where they are
            self._check_host()
            if self.state in ("live", "warning") and self._fresh and self._latest is not None:
                self._fresh = False
                self._publish(self._frame_msg())

    def _check_host(self) -> None:
        page = self._current
        if page is None:
            return
        try:
            url = page.url
        except Exception:
            return
        if self._url_ok(url):
            if self.state == "offhost":
                self._fresh = True
                self._set_state("live")
        else:
            self._set_state("offhost", host_of(url) or "another site")

    def _url_ok(self, url: str) -> bool:
        return host_allowed(self.portal, url, self.allowed_hosts) or (
            self.site and host_allowed(SITE_PORTAL, url, self.allowed_hosts))

    # -- resume on a file chooser (site sessions) ----------------------------------------------------

    def _listen_chooser(self, page) -> None:
        try:
            page.on("filechooser", self._on_filechooser)
            self._chooser_pages.append(page)
        except Exception:
            log.debug("take over %s: could not listen for file choosers", self.app_id)

    def _on_filechooser(self, chooser) -> None:
        self._spawn(self._attach_resume(chooser))

    async def _attach_resume(self, chooser) -> None:
        """The page itself asked for a file: give it the resume, byte for byte, but only on an allowed host."""
        try:
            # In the real window the owner clicked the upload button themselves, on a page they can see.
            if not (self._url_ok(chooser.page.url) or (
                    self.where == "window" and urlparse(chooser.page.url).scheme in ("http", "https"))):
                return
            path = self.resume_path
            if path is None or not Path(path).is_file():
                self._publish({"type": "notice", "text": RESUME_MISSING})
                return
            await chooser.set_files(path)
            self._publish({"type": "notice", "text": RESUME_ATTACHED})
        except Exception as e:
            log.warning("take over %s: attaching the resume failed (%s)", self.app_id, type(e).__name__)

    # -- CDP -----------------------------------------------------------------------------------------

    async def _start_stream(self, page) -> None:
        self._cdp = await page.context.new_cdp_session(page)
        self._cdp.on("Page.screencastFrame", self._on_frame)
        await self._cdp.send("Page.startScreencast", {
            "format": "jpeg", "quality": JPEG_QUALITY, "maxWidth": MAX_WIDTH, "everyNthFrame": 1})

    async def _stop_stream(self) -> None:
        cdp, self._cdp = self._cdp, None
        if cdp is None:
            return
        try:
            await cdp.send("Page.stopScreencast")
        except Exception:
            pass
        try:
            await cdp.detach()
        except Exception:
            pass

    def _on_frame(self, params: dict) -> None:
        meta = params.get("metadata") or {}
        w = int(meta.get("deviceWidth") or VIEWPORT["width"])
        h = int(meta.get("deviceHeight") or VIEWPORT["height"])
        self._latest, self._fresh, self._size = (params["data"], w, h), True, (w, h)
        if self.where == "window":
            self.touch()  # the page changed: someone is working on it
        cdp, sid = self._cdp, params.get("sessionId")
        if cdp is not None and sid is not None:
            self._spawn(self._ack(cdp, sid))

    @staticmethod
    async def _ack(cdp, sid) -> None:
        try:
            await cdp.send("Page.screencastFrameAck", {"sessionId": sid})
        except Exception:
            pass

    def _spawn(self, coro: Awaitable) -> None:
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # -- popups --------------------------------------------------------------------------------------

    def _on_popup(self, popup) -> None:
        if popup is self._page:
            return
        if self.site or self.where == "window":
            self._listen_chooser(popup)  # some sites open their upload in a new window
        self._spawn(self._vet_popup(popup))

    async def _vet_popup(self, popup) -> None:
        try:
            await popup.wait_for_load_state("domcontentloaded", timeout=POPUP_LOAD_MS)
        except Exception:
            pass
        try:
            if not self.site and self.where != "window" and not self._url_ok(popup.url):
                await popup.close()
                return
            await self._follow(popup)
            await self._add_bar(popup)
            popup.on("close", lambda *_: self._spawn(self._follow(self._page)))
        except Exception:
            log.debug("take over %s: vetting a popup failed", self.app_id)

    async def _follow(self, page) -> None:
        if self.ended or self._outcome is None or page is self._current:
            return
        await self._stop_stream()
        self._current = page
        try:
            await self._start_stream(page)
        except Exception:
            log.debug("take over %s: switching the stream failed", self.app_id)

    # -- input -----------------------------------------------------------------------------------------

    async def handle_input(self, msg: Any) -> None:
        """One client message. Counts as owner input; ignored unless the allowlisted page is live."""
        if self._outcome is None or self.ended or self.where:
            return
        self.touch()
        self._check_host()  # the pump only ticks at 2 fps: never trust a stale state for input
        cdp = self._cdp
        if isinstance(msg, dict) and msg.get("type") == "allow":
            self._allow_current(msg.get("host"))
            return
        if cdp is None or self.state == "offhost" or not isinstance(msg, dict):
            return
        try:
            for method, params in self._to_cdp(msg):
                await cdp.send(method, params)
        except Exception as e:  # never log the message: it may hold what the owner typed
            log.warning("take over %s: input relay failed (%s)", self.app_id, type(e).__name__)

    def _allow_current(self, shown: object = None) -> None:
        """The owner lets the site they were shown through (site sessions, offhost). Ignored unless the
        page is still on that exact http(s) host: a redirect since the tap must not be allowed."""
        if not self.site or self.state != "offhost" or self._current is None:
            return
        if not isinstance(shown, str) or not shown:
            return
        try:
            url = self._current.url
        except Exception:
            return
        host = host_of(url)
        if urlparse(url).scheme in ("http", "https") and host and host == shown.strip().lower():
            self.allowed_hosts.add(host)
            self._check_host()

    @staticmethod
    def _num(v) -> float | None:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            return None
        return float(v)

    def _clamp(self, x: float, y: float) -> tuple[float, float]:
        w, h = self._size
        return max(0.0, min(float(w), x)), max(0.0, min(float(h), y))

    def _to_cdp(self, msg: dict) -> list[tuple[str, dict]]:
        kind = msg.get("type")
        if kind == "tap":
            x, y = self._num(msg.get("x")), self._num(msg.get("y"))
            if x is None or y is None:
                return []
            x, y = self._clamp(x, y)
            base = {"x": x, "y": y, "button": "left", "clickCount": 1}
            return [("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y}),
                    ("Input.dispatchMouseEvent", {**base, "type": "mousePressed", "buttons": 1}),
                    ("Input.dispatchMouseEvent", {**base, "type": "mouseReleased", "buttons": 0})]
        if kind == "text":
            text = msg.get("text")
            if not isinstance(text, str) or not text or len(text) > MAX_TEXT:
                return []  # over-long messages are rejected, never truncated
            return [("Input.insertText", {"text": text})]
        if kind == "key":
            spec = KEYS.get(msg.get("key"))  # type: ignore[arg-type]
            if spec is None:
                return []
            code, vk, text = spec
            down = {"type": "keyDown", "key": msg["key"], "code": code, "windowsVirtualKeyCode": vk,
                    "nativeVirtualKeyCode": vk}
            if text:
                down["text"] = text
            return [("Input.dispatchKeyEvent", down),
                    ("Input.dispatchKeyEvent", {"type": "keyUp", "key": msg["key"], "code": code,
                                                "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk})]
        if kind == "wheel":
            x, y, dy = self._num(msg.get("x")), self._num(msg.get("y")), self._num(msg.get("dy"))
            if x is None or y is None or dy is None:
                return []
            x, y = self._clamp(x, y)
            dy = max(-MAX_WHEEL, min(MAX_WHEEL, dy))
            return [("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": x, "y": y, "deltaX": 0, "deltaY": dy})]
        return []


class TakeoverRegistry:
    """The live sessions. At most one at a time across all portals (a second request is a 409)."""

    def __init__(self) -> None:
        self._sessions: dict[int, TakeoverSession] = {}

    def live(self) -> TakeoverSession | None:
        return next(iter(self._sessions.values()), None)

    def get(self, app_id: int) -> TakeoverSession | None:
        return self._sessions.get(app_id)

    def add(self, session: TakeoverSession) -> None:
        if self._sessions:
            raise RuntimeError("a take over is already live")
        self._sessions[session.app_id] = session

    def drop(self, app_id: int) -> None:
        self._sessions.pop(app_id, None)


def challenge_result() -> ApplyResult:
    return ApplyResult("failed", reason=CHALLENGE_REASON)


async def drive(session: TakeoverSession, page, result: ApplyResult, *,
                confirmed: Callable[[], Awaitable[bool]],
                resume: Callable[[], Awaitable[ApplyResult]] | None) -> ApplyResult:
    """The adapters' shared take-over step. `result` is where the flow got stuck (needs_answer, or a
    failure incl. a challenge page); the page is handed to the owner. After "I'm done":
      * a confirmation page means applied;
      * a stuck question resumes the adapter's loop once (typed values stay on the page);
      * a failure or challenge is only checked for a confirmation, never resumed; without one the
        application goes to the owner as needs_answer with a note.
    A second stop is not handed over again (loop guard). Cancel and timeout (a dropped phone ends as a
    cancel) are also checked for a confirmation: if there is one it is applied; otherwise `result`
    comes back unchanged (the queue then restores the previous status without recording an outcome)."""
    if result.outcome == "applied" or result.external_url or result.closed:
        return result  # (a closed job has nothing for the owner to do)
    outcome = await session.hand_over(page)
    if outcome in ("cancel", "timeout"):
        # The owner may have finished on the page and left without "I'm done" (the dropped socket
        # becomes a cancel): a confirmation still means it was applied, so record that, not a cancel.
        try:
            applied = await confirmed()
        except Exception:  # the page may be gone; then it stays a cancel
            applied = False
        if not applied:
            return result
        session.reason = "done"
        return ApplyResult("applied", used_entry_ids=result.used_entry_ids)
    if outcome != "done":
        return result
    try:
        applied = await confirmed()
    except Exception:
        if not session.page_closed:
            raise
        applied = False  # the owner closed the window: nothing left to check
    if applied:
        return ApplyResult("applied", used_entry_ids=result.used_entry_ids)
    if session.page_closed:
        return ApplyResult("needs_answer", reason=NO_CONFIRMATION_NOTE, used_entry_ids=result.used_entry_ids)
    if result.outcome != "needs_answer" or resume is None:
        return ApplyResult("needs_answer", reason=NO_CONFIRMATION_NOTE, used_entry_ids=result.used_entry_ids)
    return await resume()  # a second stop is returned as it is: no automatic re-entry


def submit_guard(session: TakeoverSession | None):
    """`async with submit_guard(session):` around a final submit; a no-op outside a take-over."""
    return session.submitting() if session is not None else contextlib.nullcontext()

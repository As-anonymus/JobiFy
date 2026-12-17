"""Sign in from the phone: the owner signs in to Naukri, LinkedIn or Instahyre through a live view of the
app's own Chrome window for that site (the same `TakeoverSession` stream as Take over).

The app only opens the site's login page and hands the tab over; the owner types everything, codes and
checks included (nothing typed is logged or stored, and no check is ever solved or bypassed). When the site's
own sign-in mark appears (its session cookie changes, or Instahyre lands on a candidate page) the session ends
by itself, the site is marked signed in and its queued applications carry on.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from urllib.parse import urlparse

from .browser import open_page
from .models import PortalState
from .portals.instahyre.login import LOGIN_URL as INSTAHYRE_LOGIN, _signed_in as instahyre_signed_in
from .portals.linkedin.login import LOGIN_COOKIE as LINKEDIN_COOKIE, LOGIN_URL as LINKEDIN_LOGIN
from .portals.naukri.login import LOGIN_COOKIE as NAUKRI_COOKIE, LOGIN_URL as NAUKRI_LOGIN
from .takeover import TakeoverRegistry, TakeoverSession

log = logging.getLogger(__name__)

# portal -> (session id on the take-over stream, login page, session cookie or None for a URL check).
# Negative ids never clash with an application's.
SIGN_IN: dict[str, tuple[int, str, str | None]] = {
    "naukri": (-101, NAUKRI_LOGIN, NAUKRI_COOKIE),
    "linkedin": (-102, LINKEDIN_LOGIN, LINKEDIN_COOKIE),
    "instahyre": (-103, INSTAHYRE_LOGIN, None),
}
POLL_SECONDS = 3.0
SETTLE_SECONDS = 3.0
GOTO_TIMEOUT_MS = 30_000
_STILL_SIGNING_IN = ("/login", "/nlogin", "/checkpoint", "/uas/", "/authwall", "/signup")


def portal_for(session_id: int) -> str | None:
    return next((p for p, (sid, _, _) in SIGN_IN.items() if sid == session_id), None)


async def _cookie(ctx, name: str) -> str | None:
    for c in await ctx.cookies():
        if c["name"] == name:
            return c.get("value") or None
    return None


def _off_login_pages(url: str) -> bool:
    return not any(part in (urlparse(url).path or "/").lower() for part in _STILL_SIGNING_IN)


class PortalSignIn:
    def __init__(self, session_factory, browser, registry: TakeoverRegistry,
                 kick: Callable[[str], None] | None = None, poll: float = POLL_SECONDS,
                 settle: float = SETTLE_SECONDS) -> None:
        self._session_factory, self._browser, self._registry = session_factory, browser, registry
        self._kick, self._poll, self._settle = kick, poll, settle
        self._tasks: set[asyncio.Task] = set()

    async def run(self, portal: str, sess: TakeoverSession) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
            sess.bind_task(task)
        _, url, cookie = SIGN_IN[portal]
        page, watcher, signed = None, None, False
        outcome = "cancel"
        try:
            ctx = await self._browser.context(portal)
            initial = await _cookie(ctx, cookie) if cookie else None
            page = await open_page(ctx)
            try:
                await page.goto(url, timeout=GOTO_TIMEOUT_MS, wait_until="domcontentloaded")
            except Exception as e:  # the owner sees the error page and can retry there
                log.info("sign-in %s: opening the login page failed (%s)", portal, type(e).__name__)
            watcher = asyncio.create_task(self._watch(ctx, page, cookie, initial, sess))
            outcome = await sess.hand_over(page)
            signed = await self._signed_in(ctx, page, cookie, initial, owner_says=outcome == "done")
        except asyncio.CancelledError:
            outcome = "cancel"
        except Exception:
            log.exception("sign-in %s failed", portal)
        finally:
            if watcher is not None:
                watcher.cancel()
            await asyncio.shield(self._finish(portal, sess, page, signed))
        sess.close("signed_in" if signed else "not_signed_in", "done" if signed else outcome)

    async def _watch(self, ctx, page, cookie: str | None, initial: str | None, sess: TakeoverSession) -> None:
        """End the session by itself once the site shows it is signed in."""
        while True:
            await asyncio.sleep(self._poll)
            try:
                if cookie:
                    now = await _cookie(ctx, cookie)
                    done = bool(now) and now != initial
                else:
                    done = instahyre_signed_in(page.url)
            except Exception:
                continue
            if done:
                await asyncio.sleep(self._settle)  # let the site finish writing its session cookies
                sess.done()
                return

    @staticmethod
    async def _signed_in(ctx, page, cookie: str | None, initial: str | None, owner_says: bool) -> bool:
        try:
            if not cookie:
                return instahyre_signed_in(page.url)
            now = await _cookie(ctx, cookie)
            # A fresh session cookie; or, when the owner says they're in, a cookie and no login page showing.
            return bool(now) and (now != initial or (owner_says and _off_login_pages(page.url)))
        except Exception:
            return False

    async def _finish(self, portal: str, sess: TakeoverSession, page, signed: bool) -> None:
        try:
            if page is not None:
                await page.close()
        except Exception:
            pass
        if signed:
            try:
                with self._session_factory() as session:
                    state = session.get(PortalState, portal)
                    if state is None:
                        state = PortalState(portal=portal)
                        session.add(state)
                    state.health, state.last_error = "ok", ""
                    session.commit()
                if self._kick is not None:
                    self._kick(portal)
            except Exception as e:
                log.error("marking %s signed in failed (%s)", portal, type(e).__name__)
        self._registry.drop(sess.app_id)

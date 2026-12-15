"""Owner login bootstrap: opens a headed Microsoft Edge on the app's own Indeed profile so the owner can sign in
(for discovery and Apply with Indeed). Run: .venv/bin/python -m jobapp.portals.indeed.login"""
import asyncio
import sys

from jobapp.browser import BrowserManager
from jobapp.config import data_dir
from jobapp.tls import use_system_trust

LOGIN_URL = "https://secure.indeed.com/auth?hl=en_IN&co=IN&continue=https%3A%2F%2Fin.indeed.com%2F"
# Indeed's passport session cookie, set once signed in (CTK, the anonymous tracking cookie, is not one).
LOGIN_COOKIE = "PPID"
POLL_SECONDS = 3
TIMEOUT_SECONDS = 600
SETTLE_SECONDS = 3


async def _login_cookie(ctx) -> str | None:
    for c in await ctx.cookies():
        if c["name"] == LOGIN_COOKIE:
            return c.get("value") or None
    return None


async def wait_for_login(ctx, poll: float = POLL_SECONDS, timeout: float = TIMEOUT_SECONDS) -> bool:
    """True once a session cookie appears that was not already there (or whose value changed)."""
    initial = await _login_cookie(ctx)
    waited = 0.0
    while waited <= timeout:
        current = await _login_cookie(ctx)
        if current and current != initial:
            return True
        await asyncio.sleep(poll)
        waited += poll
    return False


async def main() -> int:
    use_system_trust()
    browser = BrowserManager(data_dir(), headless=False, fit_window=True)
    try:
        ctx = await browser.context("indeed")
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto(LOGIN_URL)
        print("Sign in to Indeed in the opened window (and any code it emails you)...")
        if not await wait_for_login(ctx):
            print("Timed out waiting for login")
            return 1
        await asyncio.sleep(SETTLE_SECONDS)  # let the session cookies finish being written
        print("Logged in")
        return 0
    finally:
        await browser.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

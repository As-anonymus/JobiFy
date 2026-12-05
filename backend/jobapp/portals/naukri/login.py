"""Owner login bootstrap: opens a headed Chrome so the owner can sign in to Naukri."""
import asyncio
import sys

from jobapp.browser import BrowserManager
from jobapp.config import data_dir
from jobapp.tls import use_system_trust

LOGIN_URL = "https://www.naukri.com/nlogin/login"
LOGIN_COOKIE = "nauk_at"  # access-token cookie; confirmed present in a logged-in profile
POLL_SECONDS = 3
TIMEOUT_SECONDS = 600
SETTLE_SECONDS = 3


async def _login_cookie(ctx) -> str | None:
    for c in await ctx.cookies():
        if c["name"] == LOGIN_COOKIE:
            return c.get("value") or None
    return None


async def wait_for_login(ctx, poll: float = POLL_SECONDS, timeout: float = TIMEOUT_SECONDS) -> bool:
    # nauk_at rotates roughly hourly, so a session that is still valid can read as a fresh login
    # here. That is acceptable because the session works.
    """True once a login cookie appears that was not already there (or whose value changed)."""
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
        ctx = await browser.context("naukri")
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto(LOGIN_URL)
        print("Complete a fresh login (and any OTP) in the opened window...")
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

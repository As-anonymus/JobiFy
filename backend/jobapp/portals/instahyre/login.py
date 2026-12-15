"""Owner login bootstrap: opens the app's own Instahyre Chrome so the owner can sign in.
Run: .venv/bin/python -m jobapp.portals.instahyre.login"""
import asyncio
import sys
from urllib.parse import urlparse

from jobapp.browser import BrowserManager
from jobapp.config import data_dir
from jobapp.tls import use_system_trust

LOGIN_URL = "https://www.instahyre.com/login/"
# Instahyre sends a signed-in candidate to its /candidate/ pages; the login page stays on /login/.
SIGNED_IN_PATH = "/candidate/"
POLL_SECONDS = 3
TIMEOUT_SECONDS = 600
SETTLE_SECONDS = 3


def _signed_in(url: str) -> bool:
    u = urlparse(url)
    return (u.hostname or "").endswith("instahyre.com") and u.path.startswith(SIGNED_IN_PATH)


async def wait_for_login(page, poll: float = POLL_SECONDS, timeout: float = TIMEOUT_SECONDS) -> bool:
    waited = 0.0
    while waited <= timeout:
        if _signed_in(page.url):
            return True
        await asyncio.sleep(poll)
        waited += poll
    return False


async def main() -> int:
    use_system_trust()
    browser = BrowserManager(data_dir(), headless=False, fit_window=True)
    try:
        ctx = await browser.context("instahyre")
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto(LOGIN_URL)
        print("Sign in to Instahyre in the opened window (use email and password or an emailed code)...")
        if not await wait_for_login(page):
            print("Timed out waiting for login")
            return 1
        await asyncio.sleep(SETTLE_SECONDS)  # let the session cookies finish being written
        print("Logged in")
        return 0
    finally:
        await browser.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

"""Owner login bootstrap: opens a headed Chrome so the owner can sign in to Naukri."""
import asyncio

from jobapp.browser import BrowserManager
from jobapp.config import data_dir
from jobapp.tls import use_system_trust

LOGIN_URL = "https://www.naukri.com/nlogin/login"
LOGIN_COOKIE = "nauk_at"  # provisional; verified in the live probe step
POLL_SECONDS = 3
TIMEOUT_SECONDS = 600


async def main() -> None:
    use_system_trust()
    browser = BrowserManager(data_dir(), headless=False)
    try:
        ctx = await browser.context("naukri")
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto(LOGIN_URL)
        print("Complete the login (and any OTP) in the opened window...")
        for _ in range(TIMEOUT_SECONDS // POLL_SECONDS):
            if any(c["name"] == LOGIN_COOKIE for c in await ctx.cookies()):
                print("Logged in")
                return
            await asyncio.sleep(POLL_SECONDS)
        print("Timed out waiting for login")
    finally:
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())

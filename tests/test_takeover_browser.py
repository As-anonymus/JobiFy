"""Take over against a real (headless) Chrome and a local page: a screencast frame arrives, and a tap
relayed as CDP input lands on the page. Every request is aborted behind a dead proxy: no live site."""
import asyncio
import base64

import pytest
from playwright.async_api import async_playwright

from jobapp.takeover import TakeoverSession

pytestmark = pytest.mark.browser

PAGE = """<html><body style="margin:0">
<button id="b" style="position:absolute;left:100px;top:100px;width:200px;height:60px"
  onclick="window.clicks = (window.clicks||0)+1">Go</button>
<input id="t" style="position:absolute;left:100px;top:200px;width:200px">
</body></html>"""


@pytest.fixture
async def page():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            channel="chrome", headless=True, proxy={"server": "http://127.0.0.1:9"},
            ignore_default_args=["--disable-extensions", "--disable-component-extensions-with-background-pages"])
        ctx = await browser.new_context(viewport={"width": 1366, "height": 860})
        await ctx.route("**/*", lambda route: route.abort())
        p = await ctx.new_page()
        await p.set_content(PAGE)
        try:
            yield p
        finally:
            await ctx.close()
            await browser.close()


async def _next(q, kind, timeout=10):
    async def pick():
        while True:
            msg = await q.get()
            if msg["type"] == kind:
                return msg

    return await asyncio.wait_for(pick(), timeout)


async def test_a_frame_arrives_and_a_tap_and_typing_land(page):
    sess = TakeoverSession(1, "naukri", fps=10)
    q = sess.subscribe()
    task = asyncio.create_task(sess.hand_over(page))
    frame = await _next(q, "frame")
    assert base64.b64decode(frame["data"])[:2] == b"\xff\xd8"  # a JPEG
    assert frame["w"] == 1280 and frame["h"] == 900  # the take-over viewport, in page CSS pixels
    await sess.handle_input({"type": "tap", "x": 150, "y": 130})
    for _ in range(50):
        if await page.evaluate("window.clicks || 0"):
            break
        await asyncio.sleep(0.05)
    assert await page.evaluate("window.clicks") == 1
    await sess.handle_input({"type": "tap", "x": 150, "y": 210})
    await sess.handle_input({"type": "text", "text": "hello"})
    await sess.handle_input({"type": "key", "key": "Backspace"})
    for _ in range(50):
        if await page.input_value("#t") == "hell":
            break
        await asyncio.sleep(0.05)
    assert await page.input_value("#t") == "hell"
    sess.done()
    assert await asyncio.wait_for(task, 5) == "done"
    assert page.viewport_size == {"width": 1366, "height": 860}  # restored

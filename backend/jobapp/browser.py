from __future__ import annotations

import asyncio
from pathlib import Path

from playwright.async_api import Browser, BrowserContext, Playwright, async_playwright

CLOSE_TIMEOUT_SECONDS = 10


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

    async def context(self, portal: str) -> BrowserContext:
        async with self._lock:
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
            ctx = await self._pw.chromium.launch_persistent_context(
                str(user_data_dir),
                channel="chrome",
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
            # Forget the context when its window is closed or Chrome dies, so the next
            # call relaunches instead of handing out a dead context.
            ctx.on("close", lambda _: self._forget(portal, ctx))
            self._contexts[portal] = ctx
            return ctx

    async def render_browser(self) -> Browser:
        """A headless Chrome with no profile, for rendering resume PDFs (separate from every portal context)."""
        async with self._lock:
            if self._render is not None and self._render.is_connected():
                return self._render
            if self._pw is None:
                self._pw = await async_playwright().start()
            self._render = await self._pw.chromium.launch(channel="chrome", headless=True)
            return self._render

    def _forget(self, portal: str, ctx: BrowserContext) -> None:
        if self._contexts.get(portal) is ctx:
            del self._contexts[portal]

    async def drop(self, portal: str, close_timeout: float = CLOSE_TIMEOUT_SECONDS) -> None:
        """Forget the portal's context and try to close it (e.g. after a hung scan)."""
        async with self._lock:
            ctx = self._contexts.pop(portal, None)
        if ctx is None:
            return
        try:
            await asyncio.wait_for(ctx.close(), timeout=close_timeout)
        except Exception:
            pass

    async def close(self) -> None:
        async with self._lock:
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

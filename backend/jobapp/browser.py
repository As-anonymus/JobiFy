from __future__ import annotations

from pathlib import Path

from playwright.async_api import BrowserContext, Playwright, async_playwright


class BrowserManager:
    """Lazily starts Playwright and keeps one persistent Chrome context per portal."""

    def __init__(self, data_dir: Path, headless: bool = False) -> None:
        self._data_dir = Path(data_dir)
        self._headless = headless
        self._pw: Playwright | None = None
        self._contexts: dict[str, BrowserContext] = {}

    async def context(self, portal: str) -> BrowserContext:
        if portal in self._contexts:
            return self._contexts[portal]
        if self._pw is None:
            self._pw = await async_playwright().start()
        user_data_dir = self._data_dir / "browser" / portal
        user_data_dir.mkdir(parents=True, exist_ok=True)
        ctx = await self._pw.chromium.launch_persistent_context(
            str(user_data_dir),
            channel="chrome",
            headless=self._headless,
            viewport={"width": 1366, "height": 860},
            locale="en-IN",
            timezone_id="Asia/Kolkata",
        )
        self._contexts[portal] = ctx
        return ctx

    async def close(self) -> None:
        for ctx in self._contexts.values():
            await ctx.close()
        self._contexts.clear()
        if self._pw is not None:
            await self._pw.stop()
            self._pw = None

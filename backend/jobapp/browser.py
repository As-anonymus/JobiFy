from __future__ import annotations

import asyncio
from pathlib import Path

from playwright.async_api import BrowserContext, Playwright, async_playwright


class BrowserManager:
    """Lazily starts Playwright and keeps one persistent Chrome context per portal."""

    def __init__(self, data_dir: Path, headless: bool = False) -> None:
        self._data_dir = Path(data_dir)
        self._headless = headless
        self._pw: Playwright | None = None
        self._contexts: dict[str, BrowserContext] = {}
        self._lock = asyncio.Lock()

    async def context(self, portal: str) -> BrowserContext:
        async with self._lock:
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
        async with self._lock:
            contexts, pw = list(self._contexts.values()), self._pw
            self._contexts.clear()
            self._pw = None
            try:
                for ctx in contexts:
                    try:
                        await ctx.close()
                    except Exception:
                        pass
            finally:
                if pw is not None:
                    await pw.stop()

"""Passive recorder: the owner applies by hand while this saves Naukri's apply-flow traffic and DOM.

It never clicks, types or navigates (apart from the single initial goto) and never closes dialogs.
Usage: python -m jobapp.portals.naukri.apply_recorder <job_url> [--out DIR]
"""
import argparse
import asyncio
import json
import re
import sys
import time
from pathlib import Path

from jobapp.browser import BrowserManager
from jobapp.config import data_dir
from jobapp.tls import use_system_trust

KEYWORDS = ("apply", "chatbot", "workflow", "questionnaire")
SNAPSHOT_SECONDS = 1.5
MAX_SECONDS = 600
PROFILE_BUSY = "Chrome profile is in use (is the app server running?) — stop it first"


def wanted(url: str) -> bool:
    low = url.lower()
    return any(k in low for k in KEYWORDS)


def _slug(url: str) -> str:
    path = url.split("?", 1)[0].split("#", 1)[0].rstrip("/")
    last = path.rsplit("/", 1)[-1] or "root"
    return re.sub(r"[^A-Za-z0-9_-]+", "_", last)[:60] or "root"


def _job_id(url: str) -> str:
    m = re.search(r"(\d{8,})", url.split("?", 1)[0])
    return m.group(1) if m else "job"


class Recorder:
    def __init__(self, out: Path) -> None:
        self.out = out
        self.seq = 0
        self.responses = 0
        self.snapshots = 0
        self._last_html: str | None = None
        self._tasks: set[asyncio.Task] = set()

    def _next(self) -> int:
        self.seq += 1
        return self.seq

    def on_response(self, resp) -> None:
        if not wanted(resp.url):
            return
        n = self._next()  # number in arrival order
        task = asyncio.ensure_future(self._save_response(resp, n))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _save_response(self, resp, n: int) -> None:
        try:
            if "json" not in (resp.headers.get("content-type") or "").lower():
                return
            body = await resp.json()
            req = resp.request
            record = {
                "url": resp.url,
                "status": resp.status,
                "method": req.method,
                "request_post_data": req.post_data,
                "body": body,
            }
            (self.out / f"{n:02d}-{_slug(resp.url)}.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
            self.responses += 1
        except Exception:
            pass  # body unavailable (redirect, aborted, page closed): ignore

    async def snapshot(self, page) -> None:
        try:
            html = await page.content()
            if html == self._last_html:
                return
            n = self._next()
            png = await page.screenshot()
            self._last_html = html
            (self.out / f"{n:02d}-page.html").write_text(html, encoding="utf-8")
            (self.out / f"{n:02d}-page.png").write_bytes(png)
            self.snapshots += 1
        except Exception:
            pass  # navigating or closing

    async def drain(self) -> None:
        if self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)


async def record(ctx, page, rec: Recorder, max_seconds: float = MAX_SECONDS) -> None:
    deadline = time.monotonic() + max_seconds
    while time.monotonic() < deadline and not page.is_closed():
        await rec.snapshot(page)
        await asyncio.sleep(SNAPSHOT_SECONDS)


async def main(argv: list[str] | None = None) -> int:
    use_system_trust()
    ap = argparse.ArgumentParser()
    ap.add_argument("job_url")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    out = args.out or data_dir() / "probe" / f"apply-{_job_id(args.job_url)}"
    out.mkdir(parents=True, exist_ok=True)
    browser = BrowserManager(data_dir(), headless=False, fit_window=True)
    try:
        try:
            ctx = await browser.context("naukri")
        except Exception:
            print(PROFILE_BUSY)
            return 2
        print(f"Recording to {out}")
        rec = Recorder(out)
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        ctx.on("response", rec.on_response)
        await page.goto(args.job_url)
        await record(ctx, page, rec)
        await rec.drain()
        print(f"Saved {rec.responses} JSON responses and {rec.snapshots} snapshots to {out}")
        return 0
    finally:
        await browser.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))

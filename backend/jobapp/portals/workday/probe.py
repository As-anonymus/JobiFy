"""Passive Workday discovery probe: opens the careers search page, then the first posting, and saves
the /wday/cxs/ JSON responses. It never clicks, types or signs in.
Usage: python -m jobapp.portals.workday.probe <careers_url> [--q TEXT] [--out DIR]
"""
import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from urllib.parse import quote

from jobapp.browser import BrowserManager
from jobapp.config import data_dir
from jobapp.portals.naukri.apply_recorder import PROFILE_BUSY, _slug
from jobapp.portals.workday.urls import parse_careers_url
from jobapp.tls import use_system_trust

MAX_SECONDS = 60
SETTLE_SECONDS = 8


def wanted(url: str) -> bool:
    return "/wday/cxs/" in url.lower()


class Probe:
    def __init__(self, out: Path) -> None:
        self.out = out
        self.seq = 0
        self.saved = 0
        self.first_path: str | None = None
        self._tasks: set[asyncio.Task] = set()

    def on_response(self, resp) -> None:
        if not wanted(resp.url):
            return
        self.seq += 1
        task = asyncio.ensure_future(self._save(resp, self.seq))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _save(self, resp, n: int) -> None:
        try:
            if "json" not in (resp.headers.get("content-type") or "").lower():
                return
            body = await resp.json()
            req = resp.request
            record = {"url": resp.url, "status": resp.status, "method": req.method,
                      "request_post_data": req.post_data, "body": body}
            (self.out / f"{n:02d}-{_slug(resp.url)}.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
            self.saved += 1
            postings = body.get("jobPostings") if isinstance(body, dict) else None
            if postings and self.first_path is None:
                self.first_path = postings[0].get("externalPath")
        except Exception:
            pass

    async def drain(self) -> None:
        if self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)


async def _wait(page, seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end and not page.is_closed():
        await asyncio.sleep(0.5)


async def _navigate(page, probe: "Probe", site, q: str) -> None:
    await page.goto(f"{site.base_url}/en-US/{site.site}?q={quote(q)}")
    await _wait(page, SETTLE_SECONDS)
    await probe.drain()
    if probe.first_path and not page.is_closed():
        await page.goto(f"{site.base_url}/en-US/{site.site}{probe.first_path}")
        await _wait(page, SETTLE_SECONDS)
    elif not probe.first_path:
        print("No jobPostings[0].externalPath captured; skipping the detail step")


async def main(argv: list[str] | None = None) -> int:
    use_system_trust()
    ap = argparse.ArgumentParser()
    ap.add_argument("careers_url")
    ap.add_argument("--q", default="")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    site = parse_careers_url(args.careers_url)
    out = args.out or data_dir() / "probe" / f"workday-{site.tenant}"
    out.mkdir(parents=True, exist_ok=True)
    browser = BrowserManager(data_dir(), headless=False, fit_window=True)
    try:
        try:
            ctx = await browser.context("workday")
        except Exception as exc:
            print(PROFILE_BUSY)
            print(f"{type(exc).__name__}: {exc}".splitlines()[0], file=sys.stderr)
            return 2
        print(f"Probing to {out}")
        probe = Probe(out)
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        ctx.on("response", probe.on_response)
        try:
            async with asyncio.timeout(MAX_SECONDS):
                await _navigate(page, probe, site, args.q)
        except TimeoutError:
            print(f"{MAX_SECONDS} s deadline reached; stopping")
        await probe.drain()
        print(f"Saved {probe.saved} JSON responses to {out}")
        return 0
    finally:
        await browser.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))

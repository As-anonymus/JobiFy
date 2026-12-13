"""Passive probe: records Naukri's invites/inbox page while the owner clicks the NVites / Pro-invites tabs.

It never clicks, types or navigates (apart from the single initial goto) and never opens an invite.
Usage: python -m jobapp.portals.naukri.invites_probe [--url URL] [--out DIR] [--seconds N] [--keywords a,b]
"""
import argparse
import asyncio
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from jobapp.browser import BrowserManager
from jobapp.config import data_dir
from jobapp.portals.naukri.apply_recorder import PROFILE_BUSY, Recorder, record
from jobapp.tls import use_system_trust

DEFAULT_URL = "https://www.naukri.com/mnjuser/inbox"
DEFAULT_SECONDS = 180
KEYWORDS = ("invite", "nvite", "recommend", "inbox", "mailbox", "recruiter")
STATIC_EXTS = (".js", ".css", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico",
               ".woff", ".woff2", ".ttf", ".otf", ".eot", ".map")


def wanted(url: str, keywords: tuple[str, ...] = KEYWORDS) -> bool:
    p = urlparse(url)
    host = (p.hostname or "").lower()
    if host != "naukri.com" and not host.endswith(".naukri.com"):
        return False
    if p.path.lower().endswith(STATIC_EXTS):
        return False
    target = (p.path + "?" + p.query).lower()
    return any(k in target for k in keywords)


class InvitesRecorder(Recorder):
    keywords: tuple[str, ...] = KEYWORDS

    def on_response(self, resp) -> None:
        if not wanted(resp.url, self.keywords):
            return
        n = self._next()
        task = asyncio.ensure_future(self._save_response(resp, n))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)


async def main(argv: list[str] | None = None) -> int:
    use_system_trust()
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--seconds", type=float, default=DEFAULT_SECONDS)
    ap.add_argument("--keywords", help="comma-separated URL words to record (default: the invite words)")
    args = ap.parse_args(argv)
    out = args.out or data_dir() / "probe" / f"invites-{datetime.now():%Y%m%d-%H%M%S}"
    out.mkdir(parents=True, exist_ok=True)
    browser = BrowserManager(data_dir(), headless=False, fit_window=True)
    try:
        try:
            ctx = await browser.context("naukri")
        except Exception as e:
            print(PROFILE_BUSY)
            print(f"{type(e).__name__}: {e}", file=sys.stderr)
            return 2
        print(f"Recording to {out}")
        rec = InvitesRecorder(out)
        if args.keywords:
            rec.keywords = tuple(k.strip().lower() for k in args.keywords.split(",") if k.strip())
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        ctx.on("response", rec.on_response)
        await page.goto(args.url)
        print(f"Loaded: {page.url}")
        await record(ctx, page, rec, args.seconds)
        await rec.drain()
        print(f"Saved {rec.responses} JSON responses and {rec.snapshots} snapshots to {out}")
        return 0
    finally:
        await browser.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))

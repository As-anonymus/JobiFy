"""Passive recorder: the owner applies by hand while this saves Workday's apply-flow /wday/ JSON and DOM.

It never clicks, types or navigates (apart from the single initial goto) and never closes dialogs.
Before opening it copies the tenant's generated account password to the clipboard (never printed) for the
owner's Create Account.
Usage: python -m jobapp.portals.workday.apply_recorder <job_url> [--out DIR]
"""
import argparse
import asyncio
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from jobapp.browser import BrowserManager
from jobapp.config import data_dir
from jobapp.portals.naukri.apply_recorder import MAX_SECONDS, PROFILE_BUSY, Recorder, record
from jobapp.portals.workday.accounts import get_or_create_password
from jobapp.portals.workday.urls import parse_careers_url
from jobapp.tls import use_system_trust


def copy_to_clipboard(text: str) -> None:
    """macOS clipboard via pbcopy; the secret goes over stdin, never argv."""
    if sys.platform == "darwin":
        subprocess.run(["pbcopy"], input=text.encode(), check=True)
    elif sys.platform == "win32":
        subprocess.run(["clip"], input=text.encode("utf-16-le"), check=True)
    else:
        print(text)


def wanted(url: str) -> bool:
    return "/wday/" in urlparse(url).path.lower()


class WorkdayRecorder(Recorder):
    def on_response(self, resp) -> None:
        if not wanted(resp.url):
            return
        n = self._next()
        task = asyncio.ensure_future(self._save_response(resp, n))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)


async def main(argv: list[str] | None = None) -> int:
    use_system_trust()
    ap = argparse.ArgumentParser()
    ap.add_argument("job_url")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    site = parse_careers_url(args.job_url)
    out = args.out or data_dir() / "recordings" / f"workday-apply-{datetime.now():%Y%m%d-%H%M%S}"
    out.mkdir(parents=True, exist_ok=True)
    browser = BrowserManager(data_dir(), headless=False, fit_window=True)
    try:
        try:
            ctx = await browser.context("workday")
        except Exception:
            print(PROFILE_BUSY)
            return 2
        password, created = get_or_create_password(site.tenant)
        copy_to_clipboard(password)  # never printed: terminal output can end up in logs or transcripts
        print(f"Workday password for {site.tenant} ({'new' if created else 'existing'}) copied to the clipboard.")
        print("Paste it (Cmd+V) into both password boxes when you click Create Account.")
        print(f"Recording to {out}")
        rec = WorkdayRecorder(out)
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        ctx.on("response", rec.on_response)
        await page.goto(args.job_url)
        await record(ctx, page, rec, MAX_SECONDS)
        await rec.drain()
        print(f"Saved {rec.responses} JSON responses and {rec.snapshots} snapshots to {out}")
        return 0
    finally:
        await browser.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))

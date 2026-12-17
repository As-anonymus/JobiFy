"""Live probe: run a real search, save the raw first-page JSON and print mapping diagnostics."""
import argparse
import asyncio
import json
from pathlib import Path

from jobapp.browser import BrowserManager
from jobapp.config import data_dir
from jobapp.matching import ProfileSpec
from jobapp.portals.naukri.adapter import SEARCH_MARKER, NaukriAdapter
from jobapp.portals.naukri.filters import build_search_url
from jobapp.portals.naukri.parse import parse_search_response
from jobapp.tls import use_system_trust

FIXTURE = Path(__file__).resolve().parents[4] / "tests" / "fixtures" / "naukri" / "live_search.json"


def find_clusters(node, path: str = "") -> list[str]:
    """Collect paths of keys that look like filter structures (e.g. 'clusters')."""
    out: list[str] = []
    if isinstance(node, dict):
        for k, v in node.items():
            p = f"{path}.{k}" if path else k
            if "cluster" in k.lower() or "filter" in k.lower():
                out.append(f"{p}: {json.dumps(v)[:600]}")
            else:
                out.extend(find_clusters(v, p))
    elif isinstance(node, list):
        for i, v in enumerate(node[:5]):
            out.extend(find_clusters(v, f"{path}[{i}]"))
    return out


async def main(keyword: str, location: str) -> None:
    use_system_trust()
    spec = ProfileSpec(id=None, name="probe", keywords=(keyword,), locations=(location,))
    browser = BrowserManager(data_dir(), headless=False, fit_window=True)
    try:
        adapter = NaukriAdapter(browser, max_pages=1)
        page = await (await browser.context("naukri")).new_page()
        status, data, final_url = await adapter._capture_json(page, build_search_url(spec, keyword), SEARCH_MARKER)
        print(f"status={status} final_url={final_url}")
        if data is None:
            print("No JSON captured (login wall or timeout).")
            return
        FIXTURE.parent.mkdir(parents=True, exist_ok=True)
        FIXTURE.write_text(json.dumps(data, indent=2), encoding="utf-8")
        postings, skipped = parse_search_response(data)
        print(f"parsed={len(postings)} skipped={skipped}")
        print("top-level keys:", list(data) if isinstance(data, dict) else type(data))
        for line in find_clusters(data):
            print("cluster:", line)
    finally:
        await browser.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--keyword", required=True)
    ap.add_argument("--location", required=True)
    args = ap.parse_args()
    asyncio.run(main(args.keyword, args.location))

"""Turn short links and ad-tracking redirects into the page they lead to: lnkd.in (LinkedIn's shortener,
which answers with a "you're leaving LinkedIn" page naming the target) and click trackers such as
ad.doubleclick.net (plain HTTP redirects). One GET without cookies, no LinkedIn login, default client
headers; anything unexpected keeps the original link."""
from __future__ import annotations

import html
import logging
import re
from urllib.parse import urlsplit

import httpx

log = logging.getLogger(__name__)

SHORTENERS = ("lnkd.in",)
TRACKERS = ("doubleclick.net", "grnh.se", "t.co", "bit.ly", "tinyurl.com", "rebrand.ly", "shorturl.at")
TIMEOUT_SECONDS = 20.0
MAX_HOPS = 8
_LNKD_TARGET = re.compile(r'<a\b[^>]*data-tracking-control-name="external_url_click"[^>]*>', re.I)
_HREF = re.compile(r'href="([^"]+)"', re.I)


def _host(url: str | None) -> str:
    return (urlsplit(url or "").hostname or "").lower()


def _on(host: str, domains: tuple[str, ...]) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def needs_resolving(url: str | None) -> bool:
    return _on(_host(url), SHORTENERS + TRACKERS)


def lnkd_target(page: str) -> str | None:
    """The target link on LinkedIn's interstitial page, or None."""
    m = _LNKD_TARGET.search(page)
    href = _HREF.search(m.group(0)) if m else None
    if not href:
        return None
    url = html.unescape(href.group(1))
    return url if urlsplit(url).scheme in ("http", "https") and not _on(_host(url), ("linkedin.com", "lnkd.in")) \
        else None


async def resolve(url: str, http: httpx.AsyncClient | None = None) -> str | None:
    """Where a short or tracking link leads, or None (not one of those, or it could not be read)."""
    if not needs_resolving(url):
        return None
    own = http is None
    http = http or httpx.AsyncClient(timeout=TIMEOUT_SECONDS, follow_redirects=True,
                                     max_redirects=MAX_HOPS)
    try:
        for _ in range(2):  # a tracker may lead to lnkd.in, or lnkd.in to a tracker
            r = await http.get(url)
            final = str(r.url)
            if _on(_host(final), SHORTENERS):
                target = lnkd_target(r.text)
                if target is None:
                    return None
                url = target
                if not needs_resolving(url):
                    return url
                continue
            return final if final != url or not needs_resolving(final) else None
        return None
    except (httpx.HTTPError, ValueError) as e:
        log.info("could not resolve a %s link: %s", _host(url), type(e).__name__)
        return None
    finally:
        if own:
            await http.aclose()

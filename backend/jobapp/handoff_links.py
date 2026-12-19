"""Apply links that are Workday or Greenhouse in disguise, rewritten to the address their robot knows, so the job
queues for that robot instead of waiting as a company-site job (owner's report 2026-12-19: Indeed jobs marked
"company site" that were Greenhouse).

- grnh.se/<code>: Greenhouse's short link (resolved by links.resolve).
- <company site>?gh_jid=<id>: a company careers page that embeds a Greenhouse board. The board's name is not in
  the link: a guess (the site's name, the company's name) counts only when Greenhouse's public Job Board API
  serves that very job id on that board.
- wd<N>.myworkdaysite.com/recruiting/<tenant>/<site>/...: Workday's other host for <tenant>.wd<N>.myworkdayjobs.com.

Anything that cannot be confirmed keeps its link."""
from __future__ import annotations

import asyncio
import logging
import re
from urllib.parse import parse_qs, urlsplit, urlunsplit

import httpx

from . import links
from .portals.greenhouse.urls import EU_API, US_API, GreenhouseJob, job_page_url, parse_job_url

log = logging.getLogger(__name__)

TIMEOUT_SECONDS = 15.0
TOTAL_SECONDS = 45.0  # the whole check, so a slow site never holds a scan or an apply run
MAX_GUESSES = 4
_GH_JID = re.compile(r"^\d{1,20}$")
_TOKEN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,79}$")
_WD_SITE = re.compile(r"^(wd\d+)\.myworkdaysite\.com$", re.I)
# Words a company name carries that a Greenhouse board name usually drops.
_SUFFIXES = ("technologies", "technology", "solutions", "services", "software", "systems", "labs", "inc", "ltd",
             "limited", "pvt", "private", "llc", "corp", "corporation", "co", "group", "global", "india")
_SKIP_LABELS = {"www", "careers", "career", "jobs", "job", "join", "work", "boards", "apply", "com", "co", "in",
                "io", "net", "org", "ai"}


def workday_from_myworkdaysite(url: str | None) -> str | None:
    """https://wd1.myworkdaysite.com/recruiting/wf/Site/job/... -> https://wf.wd1.myworkdayjobs.com/Site/job/..."""
    parts = urlsplit((url or "").strip())
    m = _WD_SITE.match(parts.hostname or "")
    segs = [s for s in parts.path.split("/") if s]
    if parts.scheme not in ("http", "https") or not m or len(segs) < 3 or segs[0].lower() != "recruiting":
        return None
    tenant = segs[1].lower()
    if not re.fullmatch(r"[a-z0-9-]+", tenant):
        return None
    return urlunsplit(("https", f"{tenant}.{m.group(1).lower()}.myworkdayjobs.com", "/" + "/".join(segs[2:]), "", ""))


def gh_jid(url: str | None) -> str | None:
    parts = urlsplit((url or "").strip())
    if parts.scheme not in ("http", "https"):
        return None
    # some sites glue a second "?" into the query (…?jobId=1?gh_jid=1): read gh_jid wherever it sits
    query = parts.query.replace("?", "&")
    jid = (parse_qs(query).get("gh_jid") or [""])[0]
    return jid if _GH_JID.match(jid) else None


def board_guesses(url: str, company: str) -> list[str]:
    """Board names to try, most likely first: the site's own name (okta.com -> okta), then the company's."""
    out: list[str] = []
    labels = [s for s in (urlsplit(url).hostname or "").lower().split(".") if s and s not in _SKIP_LABELS]
    if labels:
        out.append(labels[-1])
    words = [w for w in re.split(r"[^a-z0-9]+", (company or "").lower()) if w]
    while words and words[-1] in _SUFFIXES:
        words.pop()
    if words:
        out += ["".join(words), words[0], "-".join(words)]
    seen: list[str] = []
    for t in out:
        if _TOKEN.match(t) and t not in seen:
            seen.append(t)
    return seen[:MAX_GUESSES]


async def _greenhouse_job(http: httpx.AsyncClient, token: str, jid: str) -> GreenhouseJob | None:
    try:
        r = await http.get(f"https://{US_API}/v1/boards/{token}/jobs/{jid}")
    except httpx.HTTPError:
        return None
    if r.status_code != 200:
        return None
    try:
        body = r.json()
    except ValueError:
        return None
    if str(body.get("id")) != jid:
        return None
    own = parse_job_url(body.get("absolute_url"))
    if own is not None and own.token == token:
        return own
    # The API answers for EU boards too; Greenhouse's EU job page opens only for an EU board's job.
    try:
        eu = await http.get(f"https://job-boards.eu.greenhouse.io/{token}/jobs/{jid}")
        api = EU_API if eu.status_code == 200 else US_API
    except httpx.HTTPError:
        api = US_API
    return GreenhouseJob(token, jid, api)


async def greenhouse_from_company_page(url: str, company: str, http: httpx.AsyncClient) -> str | None:
    jid = gh_jid(url)
    if jid is None or parse_job_url(url) is not None:
        return None
    for token in board_guesses(url, company):
        job = await _greenhouse_job(http, token, jid)
        if job is not None:
            return job_page_url(job)
    return None


async def canonical(url: str | None, company: str, http: httpx.AsyncClient | None = None) -> str | None:
    """The apply link a hand-off robot recognises, or the link unchanged (None stays None)."""
    if not url:
        return url
    own = http is None
    http = http or httpx.AsyncClient(timeout=TIMEOUT_SECONDS)
    original = url
    try:
        async with asyncio.timeout(TOTAL_SECONDS):
            if links.needs_resolving(url):
                async with httpx.AsyncClient(timeout=links.TIMEOUT_SECONDS, follow_redirects=True,
                                             max_redirects=links.MAX_HOPS) as follow:
                    url = await links.resolve(url, follow) or url
            return (workday_from_myworkdaysite(url)
                    or await greenhouse_from_company_page(url, company, http)
                    or url)
    except Exception:  # a lookup must never lose the job (a timeout included)
        log.info("could not check an apply link on %s", urlsplit(original).hostname, exc_info=True)
        return url
    finally:
        if own:
            await http.aclose()

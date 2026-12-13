"""Greenhouse job and board links. Job pages live on job-boards / boards (EU: *.eu.greenhouse.io) as
/{token}/jobs/{id} or /embed/job_app?for={token}&token={id}; the public Job Board API is on
boards-api.greenhouse.io for every board (an EU board is marked by api_host EU_API, for its form host)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

US_API, EU_API = "boards-api.greenhouse.io", "boards-api.eu.greenhouse.io"
_BOARD_HOSTS = {
    "job-boards.greenhouse.io": US_API, "boards.greenhouse.io": US_API,
    "job-boards.eu.greenhouse.io": EU_API, "boards.eu.greenhouse.io": EU_API,
}
_FORM_HOST = {US_API: "job-boards.greenhouse.io", EU_API: "job-boards.eu.greenhouse.io"}
_TOKEN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,79}$")
_JOB_ID = re.compile(r"^\d{1,20}$")


@dataclass(frozen=True)
class GreenhouseJob:
    token: str
    job_id: str
    api_host: str


def _board_host(url: str | None) -> tuple[str, list[str], dict] | None:
    parts = urlsplit((url or "").strip())
    api = _BOARD_HOSTS.get((parts.hostname or "").lower())
    if parts.scheme not in ("http", "https") or api is None:
        return None
    return api, [s for s in parts.path.split("/") if s], parse_qs(parts.query)


def parse_job_url(url: str | None) -> GreenhouseJob | None:
    found = _board_host(url)
    if found is None:
        return None
    api, segs, query = found
    if segs[:2] == ["embed", "job_app"]:
        token, job_id = (query.get("for") or [""])[0], (query.get("token") or [""])[0]
    elif len(segs) >= 3 and segs[1] == "jobs":
        token, job_id = segs[0], segs[2]
    else:
        return None
    token = token.lower()
    if not _TOKEN.match(token) or not _JOB_ID.match(job_id):
        return None
    return GreenhouseJob(token, job_id, api)


def parse_board(text: str | None) -> tuple[str, str] | None:
    """(token, api host) from a bare token or any board / job link."""
    text = (text or "").strip()
    if "/" not in text and "." not in text:
        token = text.lower()
        return (token, US_API) if _TOKEN.match(token) else None
    job = parse_job_url(text)
    if job is not None:
        return job.token, job.api_host
    found = _board_host(text)
    if found is None or not found[1]:
        return None
    token = found[1][0].lower()
    return (token, found[0]) if _TOKEN.match(token) and token != "embed" else None


def embed_url(job: GreenhouseJob) -> str:
    return f"https://{_FORM_HOST[job.api_host]}/embed/job_app?for={job.token}&token={job.job_id}"


def api_base(token: str, api_host: str) -> str:
    """The public Job Board API serves every board, EU ones included, from one host: the stored
    api_host (EU_API) only marks an EU board, whose application form lives on the EU host."""
    return f"https://{US_API}/v1/boards/{token}"


def job_page_url(job: GreenhouseJob) -> str:
    """Greenhouse's own job page (company pages that embed the board may be anything)."""
    return f"https://{_FORM_HOST[job.api_host]}/{job.token}/jobs/{job.job_id}"

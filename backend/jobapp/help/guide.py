"""The in-app help guide: markdown sections, and the safe job context the Ask box may see."""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources

from jobapp.portals.base import found_via_label, portal_label

MAX_EVENTS = 20
# Events whose detail can carry answers, mail content or addresses: kept as a kind and date only.
_QUIET_KINDS = frozenset({"answered", "mail_sent", "followed_up", "mail_failed", "replied", "replied_probable"})
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


@dataclass(frozen=True)
class Section:
    id: str
    title: str
    body: str


def slugify(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


@lru_cache(maxsize=1)
def load_sections() -> list[Section]:
    text = resources.files("jobapp.help").joinpath("guide.md").read_text(encoding="utf-8")
    sections = []
    for chunk in re.split(r"(?m)^## ", text)[1:]:
        title, _, body = chunk.partition("\n")
        title, body = title.strip(), body.strip()
        if title and body:
            sections.append(Section(slugify(title), title, body))
    return sections


def _scrub(text: str) -> str:
    return _EMAIL.sub("[address]", text or "")


def job_context(app) -> dict:
    """What the AI may know about one job: its labels, status, last error and recent history. Never the
    answer bank, pending answers, resume, mail content or addresses, description or pay."""
    job = app.job
    events = sorted(app.events, key=lambda e: (e.at, e.id), reverse=True)[:MAX_EVENTS]
    return {
        "title": job.title,
        "company": job.company,
        "portal": portal_label(job),
        "found_via": found_via_label(job.found_via),
        "status": app.status,
        "last_error": _scrub(app.last_error),
        "link_checked": job.link_checked_at is not None,
        "external_kind": job.external_kind,
        "events": [{"kind": e.kind, "source": e.source,
                    "detail": "" if e.kind in _QUIET_KINDS else _scrub(e.detail),
                    "date": e.at.date().isoformat()} for e in events],
    }

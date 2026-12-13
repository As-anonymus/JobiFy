"""Shared Apify source adapter: token, budget, run, usage, then the subclass's mapping."""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from jobapp import apify, links
from jobapp.apify import ACTORS, ActorSpec, ApifyAuthError, ApifyClient
from jobapp.matching import ProfileSpec, is_stray_location
from jobapp.portals.base import JobDetail, JobPosting
from jobapp.timeutil import now_utc


class ApifySource(ABC):
    """A PortalAdapter backed by one Apify actor. The search result carries the description and
    apply link, so fetch_details makes no network call (details_inline)."""

    details_inline = True

    def __init__(self, name: str, client: ApifyClient, session_factory: Callable[[], Session],
                 clock: Callable[[], datetime] = now_utc):
        self.name = name
        self._client = client
        self._session_factory = session_factory
        self._clock = clock
        # Round-robin position per profile id. In memory only: it restarts at 0 with the app.
        self._turns: dict[int | None, int] = {}

    @property
    def spec(self) -> ActorSpec:
        return ACTORS[self.name]

    @abstractmethod
    def build_input(self, profile: ProfileSpec, turn: int) -> dict: ...

    @abstractmethod
    def to_postings(self, items: list[dict]) -> list[JobPosting]: ...

    async def discover(self, profile: ProfileSpec) -> list[JobPosting]:
        if not apify.has_token():
            raise ApifyAuthError("Apify token missing")
        usage = await apify.usage_or_skip(self._client)
        spec = self.spec
        # Separate short sessions: none stays open across the run (up to 300 s).
        with self._session_factory() as session:
            apify.check_budget(session, self.name, spec, usage, self._clock())
        turn = self._turns.get(profile.id, 0)
        # Advance before the run, so a search that keeps failing doesn't pin the rotation.
        self._turns[profile.id] = turn + 1
        items = await self._client.run_actor(spec.actor, self.build_input(profile, turn))
        with self._session_factory() as session:
            apify.record_usage(session, self.name, len(items), spec, self._clock())
        return self.to_postings(items)

    async def fetch_details(self, posting: JobPosting) -> JobDetail:
        url = posting.external_url or posting.url
        # a post's lnkd.in link or an ad-tracking redirect: store the page it leads to
        return JobDetail(description=posting.description, external_url=await links.resolve(url) or url)


def text_field(item: dict, key: str) -> str:
    """A non-empty string field, stripped, else "" (wrong types count as missing)."""
    value = item.get(key)
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return ""
    return str(value).strip()


def url_field(item: dict, key: str) -> str:
    value = text_field(item, key)
    return value if value.startswith(("https://", "http://")) else ""


def parse_posted(value) -> datetime | None:
    """ISO date or date-time (a trailing Z is UTC; naive values are taken as UTC), else None."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def job_type(value: str) -> str | None:
    """"Full-time" / "full_time" -> "full_time" (the profile's JobType values); "" -> None."""
    norm = "_".join(value.lower().replace("-", " ").split())
    return norm or None


def search_locations(profile: ProfileSpec) -> list[str]:
    """Profile locations a search can use: no stray entries, no "remote"."""
    return [loc.strip() for loc in profile.locations
            if loc.strip() and loc.strip().lower() != "remote" and not is_stray_location(loc)]


def search_keywords(profile: ProfileSpec) -> list[str]:
    return [k.strip() for k in profile.keywords if k.strip()]


def items_only(items: list) -> list[dict]:
    """Drop non-dict entries and the actors' error rows ({"result_type": "error", ...})."""
    return [i for i in items if isinstance(i, dict) and i.get("result_type") != "error"]

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select
from sqlalchemy.orm import Session

from .ingest import select_new_matches, store_match
from .models import AppSettings, PortalSettings, PortalState, Profile
from .pacing import is_active, next_scan_delay, seconds_until_active
from .portals.base import PortalAdapter, PortalError, PortalNeedsLogin
from .timeutil import now_utc

log = logging.getLogger(__name__)

NEEDS_LOGIN_MESSAGE = "Naukri login expired — log in on the Mac"
FIRST_SCAN_DELAY_SECONDS = 10


def _state(session: Session, portal: str) -> PortalState:
    state = session.get(PortalState, portal)
    if state is None:
        state = PortalState(portal=portal)
        session.add(state)
    return state


async def run_scan(
    session: Session,
    adapter: PortalAdapter,
    now: datetime,
    detail_delay: Callable[[], Awaitable[None]],
) -> dict:
    state = _state(session, adapter.name)
    app_settings = session.get(AppSettings, 1)
    if app_settings is not None and app_settings.paused:
        return {"skipped": "paused"}
    if state.health == "needs_login":
        return {"skipped": "needs_login"}

    profiles = session.scalars(
        select(Profile).where(Profile.archived.is_(False)).order_by(Profile.id)
    ).all()
    if not profiles:
        return {"seen": 0, "duplicate": 0, "filtered": 0, "new": 0}
    specs = [p.to_spec() for p in profiles]

    try:
        postings = []
        for spec in specs:
            postings.extend(await adapter.discover(spec))
        candidates, stats = select_new_matches(session, postings, specs, now)
        for c in candidates:
            await detail_delay()
            detail = await adapter.fetch_details(c.posting)
            store_match(session, c, detail, now)
    except PortalNeedsLogin:
        session.rollback()
        state.health, state.last_error = "needs_login", NEEDS_LOGIN_MESSAGE
        session.commit()
        return {"error": "needs_login"}
    except PortalError as e:
        session.rollback()
        state.health, state.last_error = "error", str(e)
        session.commit()
        return {"error": str(e)}
    except Exception as e:  # keep the scheduler alive
        log.exception("scan of %s failed", adapter.name)
        session.rollback()
        state.health, state.last_error = "error", str(e)
        session.commit()
        return {"error": str(e)}

    state.last_scan_at = now
    state.last_stats = stats
    state.health, state.last_error = "ok", ""
    session.commit()
    return stats


class ScanScheduler:
    def __init__(
        self,
        session_factory: Callable[[], Session],
        adapters: dict[str, PortalAdapter],
        rng: random.Random | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._adapters = adapters
        self._rng = rng or random.Random()
        self._scheduler = AsyncIOScheduler(
            job_defaults={"misfire_grace_time": None, "coalesce": True}
        )
        self._running: set[str] = set()

    def start(self) -> None:
        self._scheduler.start()
        first = now_utc() + timedelta(seconds=FIRST_SCAN_DELAY_SECONDS)
        for portal in self._adapters:
            self._schedule(portal, first)

    def shutdown(self) -> None:
        if self._scheduler.running:
            self._scheduler.shutdown(wait=False)

    def scan_now(self, portal: str) -> bool:
        """Queue an immediate scan. False if one is already running for the portal."""
        if portal in self._running:
            return False
        self._schedule(portal, now_utc())
        return True

    def _schedule(self, portal: str, run_at: datetime) -> None:
        self._scheduler.add_job(
            self._run, "date", run_date=run_at, args=[portal], id=portal, replace_existing=True
        )

    async def _detail_delay(self) -> None:
        await asyncio.sleep(self._rng.uniform(3, 8))

    async def _run(self, portal: str) -> None:
        if portal in self._running:
            return
        self._running.add(portal)
        session = None
        try:
            try:
                session = self._session_factory()
                ps = session.get(PortalSettings, portal) or PortalSettings(portal=portal)
                if is_active(ps, now_utc()):
                    await run_scan(session, self._adapters[portal], now_utc(), self._detail_delay)
            except Exception:
                log.exception("scan of %s crashed", portal)
                if session is not None:
                    session.rollback()
            try:
                self._reschedule(session, portal)
            except Exception:
                log.exception("rescheduling %s failed; using default delay", portal)
                self._schedule(portal, now_utc() + timedelta(seconds=self._rng.uniform(15 * 60, 25 * 60)))
        finally:
            self._running.discard(portal)
            if session is not None:
                session.close()

    def _reschedule(self, session: Session | None, portal: str) -> None:
        if session is None:
            raise RuntimeError("no database session")
        ps = session.get(PortalSettings, portal) or PortalSettings(portal=portal)
        now = now_utc()
        if is_active(ps, now):
            delay = next_scan_delay(ps, self._rng)
            if not is_active(ps, now + timedelta(seconds=delay)):
                candidate = now + timedelta(seconds=delay)
                delay += seconds_until_active(ps, candidate, self._rng)
        else:
            delay = seconds_until_active(ps, now, self._rng)
        next_at = now + timedelta(seconds=delay)
        _state(session, portal).next_scan_at = next_at
        session.commit()
        self._schedule(portal, next_at)

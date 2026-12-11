"""Site take over: the owner finishes an application on a company's own site from the phone.

The app only opens the job link in the persistent `sites` Chrome profile and hands the tab to a
`TakeoverSession`; everything after that is the owner's (nothing is clicked, typed or stored here). The
resume is attached by the session when the page itself opens a file chooser. Done means the owner says
they submitted it: the job becomes Applied.
"""
from __future__ import annotations

import asyncio
import logging

from sqlalchemy.orm import Session

from . import mailer
from .browser import open_page
from .models import Application, ApplicationEvent
from .takeover import SITE_PORTAL, TakeoverRegistry, TakeoverSession
from .timeutil import now_utc

log = logging.getLogger(__name__)

GOTO_TIMEOUT_MS = 30_000
APPLIED_DETAIL = "Applied on the company site (you confirmed)"


class SiteTakeover:
    def __init__(self, session_factory, browser, registry: TakeoverRegistry) -> None:
        self._session_factory, self._browser, self._registry = session_factory, browser, registry
        self._tasks: set[asyncio.Task] = set()

    async def run(self, app_id: int, sess: TakeoverSession) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._tasks.add(task)  # keep a reference until it finishes
            task.add_done_callback(self._tasks.discard)
            sess.bind_task(task)
        page = None
        outcome = "cancel"
        try:
            ctx = await self._browser.context(SITE_PORTAL)
            page = await open_page(ctx)
            url = self._job_url(app_id)
            try:
                await page.goto(url, timeout=GOTO_TIMEOUT_MS, wait_until="domcontentloaded")
            except Exception as e:  # the owner sees the error page; the session carries on
                log.info("site take over %s: opening the page failed (%s)", app_id, type(e).__name__)
            outcome = await sess.hand_over(page)
        except asyncio.CancelledError:
            outcome = "cancel"
        except Exception:
            log.exception("site take over %s failed", app_id)
            outcome = "cancel"
        finally:
            status = await asyncio.shield(self._finish(app_id, sess, page, outcome))
        sess.close(status, outcome)

    def _job_url(self, app_id: int) -> str:
        with self._session_factory() as session:
            app = session.get(Application, app_id)
            return app.job.external_url or ""

    async def _finish(self, app_id: int, sess: TakeoverSession, page, outcome: str) -> str:
        try:
            if page is not None:
                await page.close()
        except Exception:
            pass
        status = "matched"
        try:
            with self._session_factory() as session:
                status = self._record(session, app_id, outcome)
        except Exception as e:
            log.error("recording the site take over %s failed (%s)", app_id, type(e).__name__)
            try:  # never leave it in `takeover`: the phone is told matched
                with self._session_factory() as session:
                    app = session.get(Application, app_id)
                    if app is not None and app.status == "takeover":
                        app.status, app.priority, app.updated_at = "matched", False, now_utc()
                        session.commit()
            except Exception as e2:
                log.error("restoring site take over %s failed (%s)", app_id, type(e2).__name__)
        self._registry.drop(app_id)
        return status

    @staticmethod
    def _record(session: Session, app_id: int, outcome: str) -> str:
        app = session.get(Application, app_id)
        if app is None:
            return "matched"
        now = now_utc()
        app.updated_at, app.priority = now, False
        if outcome == "done":
            app.status, app.last_error = "applied", ""
            session.add(ApplicationEvent(application_id=app.id, kind="applied", source="owner",
                                         detail=APPLIED_DETAIL, at=now))
            try:
                mailer.queue_mail(session, app, "auto")
            except Exception:
                log.exception("queueing the recruiter mail for application %s failed", app.id)
        else:
            app.status = "matched"
            session.add(ApplicationEvent(application_id=app.id, kind="takeover_ended", source="owner",
                                         detail=outcome, at=now))
        session.commit()
        return app.status

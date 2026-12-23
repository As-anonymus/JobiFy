import asyncio
import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from jobapp import auth, db, logs
from jobapp.portal_signin import PortalSignIn
from jobapp.site_check import SiteChecker
from jobapp.site_takeover import SiteTakeover
from jobapp.takeover import TakeoverRegistry
from jobapp.api import activity as activity_api, analytics as analytics_api, push as push_api, answers as answers_api, applications, mail as mail_api, connections as connections_api, help as help_api, messages as messages_api, takeover as takeover_api, update as update_api, home, profiles, resume as resume_api, resume_check as resume_check_api, resume_versions as resume_versions_api, settings as settings_api, tailor as tailor_api, workday as workday_api, greenhouse as greenhouse_api, companies as companies_api
from jobapp.apify import ApifyClient
from jobapp.apply_queue import ApplyQueue
from jobapp.host import MACHINE
from jobapp.local_models import ModelPuller
from jobapp.app_update import AppUpdater
from jobapp.updater import PACKAGED, Updater
from jobapp.browser import BrowserManager
from jobapp.portals.apify_sources import CareersSource, IndeedJobsSource, LinkedInJobsSource, LinkedInPostsSource
from jobapp.portals.linkedin.adapter import LinkedInAdapter
from jobapp.portals.workday.adapter import WorkdayAdapter
from jobapp.portals.greenhouse.adapter import GreenhouseAdapter
from jobapp.portals.instahyre.adapter import InstahyreAdapter
from jobapp.config import Settings, get_secret, get_settings, set_secret
from jobapp.locks import PortalLocks
from jobapp.portals.naukri.adapter import NaukriAdapter
from jobapp.portals.linkedin.linkcheck import LinkChecker
from jobapp.gmail import build_gmail_client
from jobapp.inbox import InboxSorter
from jobapp.api import backups as backups_api, history as history_api, inbox as inbox_api
from jobapp.backup import Backups
from jobapp.mailer import MailWorker
from jobapp.scanner import ScanScheduler
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from jobapp import push, workday_accounts
from jobapp.account import Account
from jobapp.models import Application
from jobapp.api import setup as setup_api
from jobapp.gmail_imap import ImapGmail
from jobapp.resume_versions import seed_v1

log = logging.getLogger(__name__)
UPDATE_FIRST_CHECK_SECONDS = 5 * 60
UPDATE_CHECK_EVERY_SECONDS = 24 * 60 * 60


def create_app(settings: Settings | None = None, engine=None) -> FastAPI:
    settings = settings or get_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    if engine is None:
        engine = db.make_engine(f"sqlite:///{settings.data_dir / 'jobapp.db'}")
        db.init_db(engine)

    with Session(engine) as seed_session:
        seed_v1(seed_session, settings)
        workday_accounts.seed(seed_session)

    # Neither an owner nor Google is set: the installed app, signed in to with a PIN chosen in its setup page.
    account = None if settings.owner_email or settings.google_client_id else Account(settings.data_dir)
    if account is not None:
        settings.owner_email = account.email

    browser = BrowserManager(settings.data_dir)
    adapters = {"naukri": NaukriAdapter(browser),
                "workday": WorkdayAdapter(browser, lambda: Session(engine), settings=settings),
                "greenhouse": GreenhouseAdapter(lambda: Session(engine), http=httpx.AsyncClient(verify=True, timeout=30.0),
                                                settings=settings, browser=browser),
                "instahyre": InstahyreAdapter(browser)}

    # One client for every Apify source. Verification stays on: __main__ has already pointed Python's
    # TLS at the system trust store (jobapp.tls), so the default context is the right one.
    apify_http = httpx.AsyncClient(verify=True)
    mail_http = httpx.AsyncClient(verify=True)  # Gmail API (recruiter mail)
    apify_client = ApifyClient(apify_http, lambda: get_secret("apify_token"))
    # The apply queue's adapters. LinkedIn is also a discovery source (below, on the Apify schedule), so its
    # apply adapter lives only here and never joins the browser scan loop.
    apply_adapters = dict(adapters)
    apply_adapters["linkedin"] = LinkedInAdapter(browser, settings, lambda: Session(engine))
    sources = {s.name: s for s in (LinkedInJobsSource(apify_client, lambda: Session(engine)),
                                   CareersSource(apify_client, lambda: Session(engine)),
                                   LinkedInPostsSource(apify_client, lambda: Session(engine)),
                                   IndeedJobsSource(apify_client, lambda: Session(engine)))}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        update_check = backups_loop = logs_loop = None
        try:
            if settings.scheduler_enabled:
                locks = PortalLocks()
                app.state.apply_queue = ApplyQueue(lambda: Session(engine), apply_adapters, locks, browser=browser,
                                                   screenshots_dir=settings.data_dir / "screenshots",
                                                   takeovers=app.state.takeovers,
                                                   updating=app.state.updater.busy)
                app.state.scheduler = ScanScheduler(lambda: Session(engine), {**adapters, **sources}, browser=browser,
                                                    locks=locks, after_scan=app.state.apply_queue.kick)
                app.state.apply_queue.on_offline = lambda: app.state.scheduler.watch_connection()
                app.state.link_checker = LinkChecker(lambda: Session(engine), browser, locks,
                                                     on_handoff=lambda kind: app.state.apply_queue.kick(kind))
                app.state.site_checker = SiteChecker(lambda: Session(engine))
                app.state.mail_worker = MailWorker(lambda: Session(engine),
                                                   lambda: build_gmail_client(settings, mail_http),
                                                   settings=settings)
                app.state.inbox = InboxSorter(lambda: Session(engine), lambda: build_gmail_client(settings, mail_http))
                app.state.apply_queue.start()
                app.state.mail_worker.start()
                app.state.inbox.start()
                app.state.link_checker.start()
                app.state.site_checker.start()
                app.state.scheduler.start()
                logs_loop = asyncio.create_task(logs.loop(settings.data_dir / "logs"))
                backups_loop = asyncio.create_task(app.state.backups.loop())
                update_check = asyncio.create_task(_daily_update_check(app.state.updater))
            yield
        finally:
            for task in (update_check, backups_loop, logs_loop):
                if task is not None:
                    task.cancel()
            # Cancel in-flight scans and applies before Chrome goes away; each step on its own,
            # so one failure does not skip the rest.
            for worker in (app.state.scheduler, app.state.link_checker, app.state.site_checker, app.state.mail_worker,
                           app.state.inbox, app.state.apply_queue):
                if worker is not None:
                    try:
                        await worker.stop()
                    except Exception:
                        log.exception("stopping %s failed", type(worker).__name__)
            await browser.close()
            await apify_http.aclose()
            await mail_http.aclose()

    app = FastAPI(title="jobapp", lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine
    app.state.account = account
    app.state.imap_gmail = ImapGmail
    push.configure(lambda: Session(engine))
    app.state.portals = [*adapters, *sources]
    app.state.apify_http = apify_http
    app.state.scheduler = None
    app.state.quit = None  # the installed app's launcher sets how it is closed
    app.state.updater = Updater(settings.data_dir) if not PACKAGED else AppUpdater(
        settings.data_dir, quit_app=lambda: app.state.quit and app.state.quit(), idle=lambda: _idle(app))
    app.state.backups = Backups(settings.data_dir, engine)
    app.state.apply_queue = None
    app.state.takeovers = TakeoverRegistry()
    app.state.site_takeover = SiteTakeover(lambda: Session(engine), browser, app.state.takeovers)
    app.state.portal_sign_in = PortalSignIn(
        lambda: Session(engine), browser, app.state.takeovers,
        kick=lambda portal: app.state.apply_queue.kick(portal) if getattr(app.state, "apply_queue", None) else None)
    app.state.link_checker = None
    app.state.site_checker = None
    app.state.mail_worker = None
    app.state.inbox = None
    app.state.browser = browser
    app.state.tailor_drafts = {}
    app.state.tailor_saved = {}  # draft id -> saved version number (makes Save idempotent)
    app.state.resume_check_text = {}  # (path, mtime) -> (text, pages) of the last resume checked
    app.state.resume_chats = {}
    app.state.resume_chat_saved = {}  # (chat id, edits) -> saved version number
    app.state.ai_http = None  # tests inject an httpx client with a mock transport
    app.state.model_puller = ModelPuller(lambda: Session(engine))

    if account is None:
        auth.configure_oauth(settings)
    app.add_middleware(
        SessionMiddleware,
        secret_key=get_secret("session_secret") if account is None else _own_session_secret(),
        max_age=30 * 24 * 3600,
        same_site="lax",
        https_only=settings.public_base_url.startswith("https"),
    )
    app.include_router(auth.router)
    app.include_router(auth.api_router)
    app.include_router(setup_api.router)
    app.include_router(profiles.router)
    app.include_router(settings_api.router)
    app.include_router(applications.router)
    app.include_router(companies_api.router)
    app.include_router(mail_api.router)
    app.include_router(home.router)
    app.include_router(activity_api.router)
    app.include_router(analytics_api.router)
    app.include_router(resume_api.router)
    app.include_router(resume_versions_api.router)
    app.include_router(tailor_api.router)
    app.include_router(resume_check_api.router)
    app.include_router(answers_api.router)
    app.include_router(inbox_api.router)
    app.include_router(workday_api.router)
    app.include_router(greenhouse_api.router)
    app.include_router(connections_api.router)
    app.include_router(takeover_api.router)
    app.include_router(update_api.router)
    app.include_router(backups_api.router)
    app.include_router(push_api.router)
    app.include_router(help_api.router)
    app.include_router(messages_api.router)
    app.include_router(history_api.router)

    @app.get("/api/health")
    def health() -> dict:
        # The version lets the update helper (and the open page) see that the new code is the one running.
        return {"ok": True, "version": app.state.updater.status_version(), "machine": MACHINE}

    _mount_frontend(app, settings.frontend_dist)
    return app


def _own_session_secret() -> str:
    """The key that signs the sign-in cookie, made by JobiFy itself the first time."""
    try:
        return get_secret("session_secret")
    except RuntimeError:
        secret = secrets.token_hex(32)
    try:
        set_secret("session_secret", secret)
    except RuntimeError:
        log.warning("the password store is unavailable: everyone signs in again after a restart")
    return secret


def _idle(app: FastAPI) -> bool:
    """No application is being sent and no Take over is open."""
    with Session(app.state.engine) as session:
        busy = session.scalar(select(func.count()).select_from(Application).where(Application.status.in_(update_api.IN_FLIGHT)))
    queue = app.state.apply_queue
    return not busy and (queue is None or not queue.any_applying())


async def _daily_update_check(updater: Updater) -> None:
    """Fetch the upstream branch a few minutes after start, then once a day, so Profile can show an update."""
    await asyncio.sleep(UPDATE_FIRST_CHECK_SECONDS)
    while True:
        try:
            if updater.status()["mode"] in ("git", "unlinked", "app"):  # a check also links an unlinked branch
                await asyncio.to_thread(updater.fetch)
        except Exception:
            log.exception("update check failed")
        await asyncio.sleep(UPDATE_CHECK_EVERY_SECONDS)


def _mount_frontend(app: FastAPI, dist: Path) -> None:
    """Serve the built PWA: /assets, /logos, top-level dist files, and index.html for every other GET."""
    index = dist / "index.html"
    if not index.is_file():
        return
    dist = dist.resolve()
    for folder in ("assets", "logos"):  # logos: the site icons on Home's source cards
        if (dist / folder).is_dir():
            app.mount(f"/{folder}", StaticFiles(directory=dist / folder), name=folder)

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        if path == "api" or path.startswith(("api/", "auth/")) or path == "auth":
            raise HTTPException(status_code=404)
        candidate = (dist / path).resolve()
        if path and candidate.parent == dist and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(index)

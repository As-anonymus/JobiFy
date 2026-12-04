from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.middleware.sessions import SessionMiddleware

from jobapp import auth, db
from jobapp.api import applications, home, profiles, settings as settings_api
from jobapp.browser import BrowserManager
from jobapp.config import Settings, get_secret, get_settings
from jobapp.portals.naukri.adapter import NaukriAdapter
from jobapp.scanner import ScanScheduler
from sqlalchemy.orm import Session


def create_app(settings: Settings | None = None, engine=None) -> FastAPI:
    settings = settings or get_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    if engine is None:
        engine = db.make_engine(f"sqlite:///{settings.data_dir / 'jobapp.db'}")
        db.init_db(engine)

    browser = BrowserManager(settings.data_dir)
    adapters = {"naukri": NaukriAdapter(browser)}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if settings.scheduler_enabled:
            app.state.scheduler = ScanScheduler(lambda: Session(engine), adapters)
            app.state.scheduler.start()
        try:
            yield
        finally:
            if app.state.scheduler is not None:
                app.state.scheduler.shutdown()
            await browser.close()

    app = FastAPI(title="jobapp", lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine
    app.state.portals = list(adapters)
    app.state.scheduler = None

    auth.configure_oauth(settings)
    app.add_middleware(
        SessionMiddleware,
        secret_key=get_secret("session_secret"),
        max_age=30 * 24 * 3600,
        same_site="lax",
        https_only=settings.public_base_url.startswith("https"),
    )
    app.include_router(auth.router)
    app.include_router(auth.api_router)
    app.include_router(profiles.router)
    app.include_router(settings_api.router)
    app.include_router(applications.router)
    app.include_router(home.router)

    @app.get("/api/health")
    def health() -> dict[str, bool]:
        return {"ok": True}

    return app

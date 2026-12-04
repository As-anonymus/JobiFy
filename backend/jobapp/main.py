from fastapi import FastAPI
from starlette.middleware.sessions import SessionMiddleware

from jobapp import auth, db
from jobapp.api import profiles
from jobapp.config import Settings, get_secret, get_settings


def create_app(settings: Settings | None = None, engine=None) -> FastAPI:
    settings = settings or get_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    if engine is None:
        engine = db.make_engine(f"sqlite:///{settings.data_dir / 'jobapp.db'}")
        db.init_db(engine)

    app = FastAPI(title="jobapp")
    app.state.settings = settings
    app.state.engine = engine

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

    @app.get("/api/health")
    def health() -> dict[str, bool]:
        return {"ok": True}

    return app

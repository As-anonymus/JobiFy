from fastapi import FastAPI

from jobapp import db
from jobapp.config import Settings, get_settings


def create_app(settings: Settings | None = None, engine=None) -> FastAPI:
    settings = settings or get_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    if engine is None:
        engine = db.make_engine(f"sqlite:///{settings.data_dir / 'jobapp.db'}")
        db.init_db(engine)

    app = FastAPI(title="jobapp")
    app.state.settings = settings
    app.state.engine = engine

    @app.get("/api/health")
    def health() -> dict[str, bool]:
        return {"ok": True}

    return app

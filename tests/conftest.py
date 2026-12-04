import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from jobapp import db
from jobapp.config import Settings
from jobapp.main import create_app


@pytest.fixture
def settings_factory(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBAPP_SESSION_SECRET", "test-session-secret")
    monkeypatch.setenv("JOBAPP_GOOGLE_CLIENT_SECRET", "test-google-secret")

    def make(**overrides) -> Settings:
        values = dict(
            data_dir=tmp_path / "data",
            owner_email="owner@example.com",
            scheduler_enabled=False,
        )
        values.update(overrides)
        return Settings(**values)

    return make


@pytest.fixture
def settings(settings_factory):
    return settings_factory()


@pytest.fixture
def engine():
    eng = db.make_engine("sqlite://", poolclass=StaticPool)
    db.init_db(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def session(engine):
    with Session(engine) as s:
        yield s


@pytest.fixture
def client(settings, engine):
    with TestClient(create_app(settings, engine=engine)) as c:
        yield c

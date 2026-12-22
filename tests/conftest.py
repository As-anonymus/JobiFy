import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from jobapp import db
from jobapp.config import Settings
from jobapp.main import create_app


@pytest.fixture(autouse=True)
def is_online(monkeypatch):
    """No test opens a real connection to see if the computer is online; set value to False to go offline."""
    from jobapp import net

    class Net:
        value = True

    state = Net()

    async def online():
        return state.value

    monkeypatch.setattr(net, "online", online)
    return state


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


@pytest.fixture
def make_job(session):
    counter = iter(range(1, 10_000))

    def make(**overrides):
        from jobapp.models import Job

        n = next(counter)
        values = dict(
            portal="naukri",
            portal_job_id=f"J{n}",
            title="Data Scientist",
            company="Acme",
            url=f"https://example.com/job/{n}",
            location_text="Bengaluru",
            salary_text="",
            description="desc",
            dedupe_key=f"acme|data scientist|{n}",
        )
        values.update(overrides)
        job = Job(**values)
        session.add(job)
        session.flush()
        return job

    return make


@pytest.fixture
def owner_client(settings, engine):
    from jobapp import auth

    app = create_app(settings, engine=engine)
    app.dependency_overrides[auth.require_owner] = lambda: "owner@example.com"
    with TestClient(app) as c:
        yield c


@pytest.fixture
def profile_row(session):
    from helpers import spec
    from jobapp.models import Profile

    s = spec()
    p = Profile(
        name=s.name,
        keywords=list(s.keywords),
        locations=list(s.locations),
        work_modes=list(s.work_modes),
    )
    session.add(p)
    session.commit()
    return p


@pytest.fixture
def make_application(session, make_job):
    counter = iter(range(1, 10_000))

    def make(status="matched", score=50, title="Data Scientist", company="Acme Health", events=(),
             profile=None, posted_at=None, updated_at=None):
        from jobapp.models import Application, ApplicationEvent
        from jobapp.timeutil import now_utc

        n = next(counter)
        job = make_job(portal_job_id=f"APP{n}", title=title, company=company, posted_at=posted_at,
                       dedupe_key=f"app|{n}")
        app = Application(job_id=job.id, profile_id=profile.id if profile else None, score=score,
                          matched_keywords=["python"], status=status, updated_at=updated_at or now_utc())
        session.add(app)
        session.flush()
        for kind, at in events:
            session.add(ApplicationEvent(application_id=app.id, kind=kind, source="naukri", at=at))
        session.commit()
        return app

    return make


@pytest.fixture
def fake_keyring(monkeypatch):
    """In-memory keyring so tests never touch the real Keychain."""
    import keyring
    import keyring.errors

    store: dict[tuple[str, str], str] = {}

    def delete_password(service, name):
        if (service, name) not in store:
            raise keyring.errors.PasswordDeleteError("missing")
        del store[(service, name)]

    monkeypatch.setattr(keyring, "get_password", lambda service, name: store.get((service, name)))
    monkeypatch.setattr(keyring, "set_password", lambda service, name, value: store.__setitem__((service, name), value))
    monkeypatch.setattr(keyring, "delete_password", delete_password)
    return store


@pytest.fixture(autouse=True)
def _push_isolation(monkeypatch):
    """Push never reaches a real service or the real DB/Keychain from a test: a recording fake sender, no
    session factory (until a test configures one) and clean grouping state."""
    from jobapp import push

    sent: list[tuple[dict, str]] = []
    monkeypatch.setattr(push, "_sender", lambda sub, payload, vapid: sent.append((sub, payload)))
    monkeypatch.setattr(push, "_session_factory", None)
    push.reset()
    return sent


@pytest.fixture(autouse=True)
def _no_real_local_model(monkeypatch):
    """Tests never reach the real Ollama on this Mac: a closed port unless a test injects a mock client."""
    from jobapp import bank_similar, local_llm
    monkeypatch.setattr(bank_similar, "EMBED_URL", "http://127.0.0.1:9/api/embed")
    monkeypatch.setattr(local_llm, "CHAT_URL", "http://127.0.0.1:9/api/chat")
    bank_similar._cache.clear()

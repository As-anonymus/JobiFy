"""Daily backups, and going back to one without ever sending an application twice."""
import zipfile
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from jobapp import db
from jobapp.backup import BackupError, Backups
from jobapp.models import AnswerEntry, AppSettings, Application, ApplicationEvent, Job, Mail
from jobapp.timeutil import now_utc


@pytest.fixture
def data(tmp_path):
    folder = tmp_path / "data"
    (folder / "resume" / "versions").mkdir(parents=True)
    (folder / "resume" / "resume.pdf").write_bytes(b"original")
    (folder / "resume" / "versions" / "v2.pdf").write_bytes(b"two")
    return folder


@pytest.fixture
def engine(data):
    eng = db.make_engine(f"sqlite:///{data / 'jobapp.db'}")
    db.init_db(eng)
    yield eng
    eng.dispose()


class Clock:
    def __init__(self):
        self.now = now_utc()

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def backups(data, engine, clock):
    return Backups(data, engine, clock)


def add(engine, ref, status, **values):
    with Session(engine) as s:
        job = Job(portal="naukri", portal_job_id=ref, title=f"Job {ref}", company="Acme", url="https://x.test",
                  location_text="", salary_text="", description="d", dedupe_key=ref)
        s.add(job)
        s.flush()
        app = Application(job_id=job.id, score=90, matched_keywords=[], status=status, **values)
        s.add(app)
        s.commit()
        return app.id


def statuses(engine):
    with Session(engine) as s:
        return {a.job.portal_job_id: a.status for a in s.scalars(select(Application))}


def test_a_backup_holds_the_data_and_the_resumes_and_no_other_files(backups, engine, data):
    add(engine, "1", "matched")
    (data / "browser").mkdir()
    (data / "browser" / "Cookies").write_text("secret")
    made = backups.run()
    with zipfile.ZipFile(made) as z:
        assert sorted(z.namelist()) == ["jobapp.db", "resume/resume.pdf", "resume/versions/v2.pdf"]
    assert made.stat().st_mode & 0o077 == 0 and not backups.due()
    assert [p.name for p in backups.folder.iterdir()] == [made.name]


def test_only_the_newest_14_days_are_kept_and_other_files_are_left_alone(backups, clock, tmp_path):
    second = tmp_path / "usb"
    second.mkdir()
    (second / "holiday.zip").write_text("mine")
    backups.set_folder(str(second))
    backups.folder.mkdir(parents=True)
    (backups.folder / "notes.zip").write_text("mine")
    first = backups.run().name
    for _ in range(14):
        clock.now += timedelta(days=1)
        assert backups.due()
        backups.run()
    daily = [b["name"] for b in backups.list()]
    assert len(daily) == 14 and first not in daily
    assert (backups.folder / "notes.zip").exists() and (second / "holiday.zip").exists()
    assert len(list((second / "JobiFy backups").iterdir())) == 14


def test_a_missing_second_folder_never_costs_the_backup(backups, tmp_path):
    usb = tmp_path / "usb"
    usb.mkdir()
    backups.set_folder(str(usb))
    usb.rmdir()
    assert backups.run().is_file()
    st = backups.status()
    assert "second folder" in st["folder_error"] and st["error"] == "" and not usb.exists()


@pytest.mark.parametrize("folder", ["relative/path", "/no/such/folder"])
def test_a_wrong_second_folder_is_refused(backups, folder):
    with pytest.raises(BackupError):
        backups.set_folder(folder)
    with pytest.raises(BackupError):
        backups.set_folder(str(backups.data_dir))


def test_a_failed_backup_is_reported_and_leaves_no_half_file(backups, monkeypatch):
    def full(*a):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("jobapp.backup._copy_db", full)
    with pytest.raises(OSError):
        backups.run()
    assert backups.status()["error"] == "The last backup failed: No space left on device"
    assert list(backups.folder.iterdir()) == []


def test_going_back_keeps_everything_already_sent(backups, engine, data):
    waiting, moving, dropped = add(engine, "waiting", "matched"), add(engine, "moving", "queued"), add(engine, "drop", "queued")
    unsure = add(engine, "unsure", "matched")
    with Session(engine) as s:
        s.add(AnswerEntry(label="Notice", answer="30 days", aliases=[], kind="text"))
        s.commit()
    name = backups.run().name
    # since then: two were sent, one skipped, one may have been sent, a new one was found and sent
    new = add(engine, "new", "applied")
    now = now_utc()
    with Session(engine) as s:
        for i in (waiting, moving, new):
            s.get(Application, i).status = "applied"
            s.add(ApplicationEvent(application_id=i, kind="applied", source="naukri", at=now))
        s.get(Application, dropped).status = "skipped"
        u = s.get(Application, unsure)
        u.status, u.last_error = "failed", "Submitted but no confirmation seen"
        s.add(Mail(application_id=waiting, to_addr="hr@x.test", state="sent", subject="Hi"))
        s.scalar(select(AnswerEntry).where(AnswerEntry.label == "Notice")).answer = "wrong"
        s.commit()
    (data / "resume" / "versions" / "v2.pdf").write_bytes(b"changed")

    result = backups.restore(name)

    assert statuses(engine) == {"waiting": "applied", "moving": "applied", "new": "applied", "unsure": "failed",
                                "drop": "matched"}  # never queued again by itself
    with Session(engine) as s:
        assert s.scalar(select(AnswerEntry.answer).where(AnswerEntry.label == "Notice")) == "30 days"
        assert s.get(AppSettings, 1).paused is True
        assert s.scalar(select(Mail.state)) == "sent"
        assert len(s.scalars(select(ApplicationEvent).where(ApplicationEvent.kind == "applied")).all()) == 3
    assert (data / "resume" / "versions" / "v2.pdf").read_bytes() == b"two"
    # and back again: today's data was saved first
    backups.restore(result["saved_as"])
    with Session(engine) as s:
        assert s.scalar(select(AnswerEntry.answer).where(AnswerEntry.label == "Notice")) == "wrong"


def test_a_damaged_backup_changes_nothing(backups, engine):
    add(engine, "1", "matched")
    name = backups.run().name
    (backups.folder / name).write_bytes(b"not a zip")
    with pytest.raises(BackupError, match="damaged"):
        backups.restore(name)
    assert statuses(engine) == {"1": "matched"}
    with Session(engine) as s:
        assert not s.get(AppSettings, 1).paused
    for bad in ("../jobapp.db", "notes.zip", "2020-01-01.zip"):
        with pytest.raises(BackupError):
            backups.restore(bad)


def test_the_api_refuses_to_restore_while_an_application_is_being_sent(settings_factory, data, engine):
    from jobapp import auth
    from jobapp.main import create_app

    app = create_app(settings_factory(data_dir=data), engine=engine)
    with TestClient(app) as c:
        assert c.get("/api/backups").status_code == 401
        app.dependency_overrides[auth.require_owner] = lambda: "owner"
        name = c.post("/api/backups").json()["backups"][0]["name"]
        i = add(engine, "1", "applying")
        assert c.post(f"/api/backups/{name}/restore").status_code == 409
        with Session(engine) as s:
            s.get(Application, i).status = "matched"
            s.commit()
        assert c.post(f"/api/backups/{name}/restore").status_code == 200
        assert c.put("/api/backups/folder", json={"folder": "/no/such"}).status_code == 422

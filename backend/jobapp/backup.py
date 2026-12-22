"""Daily backup of the database and the resumes, and going back to one.

Each backup is one zip in <data>/backups/daily, named by its local date; the newest KEEP are kept, here and in
the owner's optional second folder. Passwords and keys live in the system's own store and are never in it.

Going back keeps every application already sent since that day (otherwise the robots could send it again), saves
today's data first and leaves the app paused, so the owner looks before anything runs."""
from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import zipfile
from collections.abc import Callable
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from . import db
from .models import AppSettings, Application, ApplicationEvent, Job, Mail, Profile
from .timeutil import local_date, now_utc

log = logging.getLogger(__name__)

KEEP = 14
KEEP_BEFORE_RESTORE = 5
FIRST_CHECK_SECONDS = 2 * 60
CHECK_EVERY_SECONDS = 60 * 60
STALE_AFTER = timedelta(days=2)
DB_NAME = "jobapp.db"
SECOND_FOLDER = "JobiFy backups"
DAILY = re.compile(r"^\d{4}-\d{2}-\d{2}\.zip$")
BEFORE = re.compile(r"^before-restore-\d{8}-\d{6}\.zip$")
SENT = ("applied", "interview", "offer", "rejected")
MOVING = ("queued", "applying", "takeover", "takeover_queued")


class BackupError(Exception):
    """A reason the owner can read."""


def _copy_db(source: Path, dest: Path) -> None:
    """A consistent copy of a database in use, checked before it counts."""
    with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(dest)) as out:
        src.backup(out)
        if out.execute("pragma quick_check").fetchone()[0] != "ok":
            raise BackupError("The database copy didn't pass its check")


def _prune(folder: Path, pattern: re.Pattern, keep: int) -> None:
    for old in sorted((p for p in folder.iterdir() if pattern.match(p.name)), key=lambda p: p.name)[:-keep]:
        old.unlink()


class Backups:
    def __init__(self, data_dir: Path, engine: Engine, clock: Callable[[], datetime] = now_utc) -> None:
        self.data_dir, self.engine, self._clock = Path(data_dir), engine, clock
        self.folder = self.data_dir / "backups" / "daily"
        self.error = ""  # the last try's, shown in Profile
        self.folder_error = ""
        self._lock = threading.Lock()

    # -- making one ------------------------------------------------------------------------------

    def _second(self) -> Path | None:
        with Session(self.engine) as session:
            row = session.get(AppSettings, 1)
            return Path(row.backup_folder) if row is not None and row.backup_folder else None

    def _write(self, name: str) -> Path:
        self.folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.folder, prefix=".making-") as tmp:
            copy, made = Path(tmp) / DB_NAME, Path(tmp) / name
            _copy_db(self.data_dir / DB_NAME, copy)
            with zipfile.ZipFile(made, "w", zipfile.ZIP_DEFLATED) as z:
                z.write(copy, DB_NAME)
                resumes = self.data_dir / "resume"
                for p in sorted(resumes.rglob("*")) if resumes.is_dir() else ():
                    if p.is_file() and not p.name.startswith("."):
                        z.write(p, PurePosixPath("resume", *p.relative_to(resumes).parts).as_posix())
            os.chmod(made, 0o600)
            os.replace(made, self.folder / name)
        return self.folder / name

    def _copy_out(self, made: Path) -> None:
        self.folder_error = ""
        second = self._second()
        if second is None:
            return
        try:
            if not second.is_dir():  # never created here: an unplugged drive must not become a plain folder
                raise BackupError("the folder isn't there (is the drive connected?)")
            out = second / SECOND_FOLDER
            out.mkdir(exist_ok=True)
            part = out / f".{made.name}.part"
            shutil.copyfile(made, part)
            os.replace(part, out / made.name)
            _prune(out, DAILY, KEEP)
        except (OSError, BackupError) as e:
            self.folder_error = f"Couldn't copy to your second folder: {getattr(e, 'strerror', None) or e}"
            log.warning("backup copy to the second folder failed: %s", e)

    def run(self) -> Path:
        """Back up now, replacing today's."""
        with self._lock:
            try:
                made = self._write(f"{local_date(self._clock()).isoformat()}.zip")
                _prune(self.folder, DAILY, KEEP)
            except Exception as e:
                self.error = f"The last backup failed: {getattr(e, 'strerror', None) or e}"
                raise
            self.error = ""
            self._copy_out(made)
            return made

    def due(self) -> bool:
        return not (self.folder / f"{local_date(self._clock()).isoformat()}.zip").is_file()

    async def loop(self) -> None:
        """One backup a day, looked at hourly: a computer that was off or asleep catches up."""
        await asyncio.sleep(FIRST_CHECK_SECONDS)
        while True:
            try:
                if self.due():
                    await asyncio.to_thread(self.run)
            except Exception:
                log.exception("daily backup failed")
            await asyncio.sleep(CHECK_EVERY_SECONDS)

    # -- looking ---------------------------------------------------------------------------------

    def list(self) -> list[dict]:
        if not self.folder.is_dir():
            return []
        found = [p for p in self.folder.iterdir() if DAILY.match(p.name) or BEFORE.match(p.name)]
        out = [{"name": p.name, "at": datetime.fromtimestamp(p.stat().st_mtime, now_utc().tzinfo),
                "size_bytes": p.stat().st_size, "before_restore": bool(BEFORE.match(p.name))} for p in found]
        return sorted(out, key=lambda b: b["at"], reverse=True)

    def status(self) -> dict:
        backups = self.list()
        daily = [b for b in backups if not b["before_restore"]]
        last = daily[0]["at"] if daily else None
        second = self._second()
        return {"backups": backups, "last_at": last, "error": self.error, "folder_error": self.folder_error,
                "stale": last is not None and self._clock() - last > STALE_AFTER, "keep": KEEP,
                "folder": str(second) if second else None}

    def set_folder(self, folder: str | None) -> None:
        text = (folder or "").strip()
        if text:
            path = Path(text).expanduser()
            if not path.is_absolute() or not path.is_dir():
                raise BackupError("That folder isn't on this computer. Enter its full path.")
            if path.resolve().is_relative_to(self.data_dir.resolve()):
                raise BackupError("Choose a folder outside JobiFy's own data folder.")
            if not os.access(path, os.W_OK):
                raise BackupError("JobiFy can't write to that folder.")
            text = str(path)
        with Session(self.engine) as session:
            session.get(AppSettings, 1).backup_folder = text or None
            session.commit()
        self.folder_error = ""

    # -- going back ------------------------------------------------------------------------------

    def restore(self, name: str) -> dict:
        """Put the data of backup `name` back. Raises BackupError with nothing changed when it can't."""
        if not (DAILY.match(name) or BEFORE.match(name)) or not (self.folder / name).is_file():
            raise BackupError("That backup isn't there any more")
        with self._lock, tempfile.TemporaryDirectory(dir=self.folder, prefix=".restoring-") as tmp:
            old = Path(tmp) / DB_NAME
            try:
                with zipfile.ZipFile(self.folder / name) as z:
                    if z.testzip() is not None:
                        raise BackupError("That backup file is damaged")
                    resumes = [n for n in z.namelist() if _resume_name(n)]
                    z.extractall(tmp, [DB_NAME, *resumes])
                with closing(sqlite3.connect(old)) as c:
                    if c.execute("pragma quick_check").fetchone()[0] != "ok":
                        raise BackupError("That backup file is damaged")
            except (zipfile.BadZipFile, KeyError, sqlite3.DatabaseError) as e:
                raise BackupError("That backup file is damaged") from e
            # Everything is prepared on the copy, so the live data changes in one step or not at all.
            saved = self._write(f"before-restore-{self._clock():%Y%m%d-%H%M%S}.zip")
            live = Path(tmp) / "live.db"
            with zipfile.ZipFile(saved) as z, z.open(DB_NAME) as src, open(live, "wb") as out:
                shutil.copyfileobj(src, out)
            kept = _keep_sent(live, old)
            try:
                with closing(sqlite3.connect(old)) as src, \
                        closing(sqlite3.connect(self.data_dir / DB_NAME, timeout=20)) as dest:
                    src.backup(dest)
            except sqlite3.OperationalError as e:
                raise BackupError("JobiFy is busy. Try again in a minute.") from e
            for n in resumes:
                target = self.data_dir / PurePosixPath(n)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(Path(tmp) / n, target)
            _prune(self.folder, BEFORE, KEEP_BEFORE_RESTORE)
        self.engine.dispose()
        return {"restored": name, "saved_as": saved.name, "kept_applications": kept}


def _resume_name(name: str) -> bool:
    parts = PurePosixPath(name).parts
    return len(parts) > 1 and parts[0] == "resume" and ".." not in parts and "\\" not in name and ":" not in name


def _values(row, skip: tuple[str, ...]) -> dict:
    return {c.key: getattr(row, c.key) for c in type(row).__mapper__.column_attrs if c.key not in skip}


def _keep_sent(live_db: Path, old_db: Path) -> int:
    """Carry every application (and recruiter email) that already went out from the live data into the older
    data, then pause the app there. Returns how many were changed or added."""
    live_engine, old_engine = (db.make_engine(f"sqlite:///{p}") for p in (live_db, old_db))
    changed = 0
    try:
        db.init_db(old_engine)  # a backup from an older version gets today's columns
        with Session(live_engine) as live, Session(old_engine) as old:
            # What was on its way out that day waits in Review instead: some of it was sent or skipped since.
            for app in old.scalars(select(Application).where(Application.status.in_(MOVING))):
                app.status, app.priority, app.retry_at = "matched", False, None
            for app in live.scalars(select(Application).order_by(Application.id)):
                mail = app.mail if app.mail is not None and app.mail.state != "pending" else None
                sent = (app.status in SENT or (app.last_error or "").startswith("Submitted")
                        or any(e.kind == "applied" for e in app.events))
                if not sent and mail is None:
                    continue
                job = old.scalar(select(Job).where(Job.portal == app.job.portal,
                                                   Job.portal_job_id == app.job.portal_job_id))
                if job is None:
                    job = Job(**_values(app.job, ("id", "duplicate_of_id")))
                    old.add(job)
                    old.flush()
                mine = old.scalar(select(Application).where(Application.job_id == job.id))
                values = _values(app, ("id", "job_id", "profile_id"))
                if mine is None:
                    known = app.profile_id is not None and old.get(Profile, app.profile_id) is not None
                    mine = Application(job_id=job.id, profile_id=app.profile_id if known else None, **values)
                    old.add(mine)
                    changed += 1
                else:
                    changed += mine.status != app.status
                    for key, value in values.items():
                        setattr(mine, key, value)
                old.flush()
                have = {(e.kind, e.at) for e in old.scalars(
                    select(ApplicationEvent).where(ApplicationEvent.application_id == mine.id))}
                old.add_all(ApplicationEvent(application_id=mine.id, **_values(e, ("id", "application_id")))
                            for e in app.events if (e.kind, e.at) not in have)
                if mail is not None:
                    row = old.scalar(select(Mail).where(Mail.application_id == mine.id)) or Mail(application_id=mine.id)
                    for key, value in _values(mail, ("id", "application_id")).items():
                        setattr(row, key, value)
                    old.add(row)
            now_settings, settings = live.get(AppSettings, 1), old.get(AppSettings, 1)
            settings.paused = True
            settings.backup_folder = now_settings.backup_folder
            settings.last_version_number = max(settings.last_version_number or 0, now_settings.last_version_number or 0)
            old.commit()
    finally:
        live_engine.dispose()
        old_engine.dispose()
    return changed

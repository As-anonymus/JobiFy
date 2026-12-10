"""Numbered resume versions. v1 is the uploaded original and is never modified or deleted."""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import Settings, get_settings
from .models import AppSettings, ResumeVersion


class VersionError(Exception):
    pass


def versions_dir(settings: Settings) -> Path:
    return settings.data_dir / "resume" / "versions"


def seed_v1(session: Session, settings: Settings) -> None:
    """Create v1 from the uploaded resume (idempotent); v1 starts as the default."""
    if session.scalar(select(ResumeVersion).where(ResumeVersion.number == 1)) is not None:
        return
    if settings.resume_path is None:
        return
    has_default = session.scalar(select(ResumeVersion.id).where(ResumeVersion.is_default.is_(True))) is not None
    session.add(ResumeVersion(number=1, label="Original", pdf_path=str(settings.resume_path),
                              is_default=not has_default))
    session.commit()


def next_number(session: Session) -> int:
    """The next version number: above every number ever issued, so a deleted number stays retired."""
    row = session.get(AppSettings, 1)
    if row is None:
        row = AppSettings(id=1)
        session.add(row)
        session.flush()
    highest = max(session.scalar(select(func.max(ResumeVersion.number))) or 0, row.last_version_number or 0)
    row.last_version_number = highest + 1
    return highest + 1


def _usable(version: ResumeVersion | None) -> Path | None:
    if version is None:
        return None
    path = Path(version.pdf_path)
    return path if path.is_file() else None


def resume_for(session: Session, job_id: int | None, settings: Settings | None = None) -> Path:
    """The file to upload for `job_id`: its newest saved version, else the default, else the original."""
    if job_id is not None:
        for version in session.scalars(select(ResumeVersion).where(ResumeVersion.job_id == job_id)
                                       .order_by(ResumeVersion.number.desc())):
            if (path := _usable(version)) is not None:
                return path
    default = session.scalar(select(ResumeVersion).where(ResumeVersion.is_default.is_(True)))
    if (path := _usable(default)) is not None:
        return path
    settings = settings or get_settings()
    # The original may be missing or unset: callers check is_file() and report "resume not found".
    return Path(settings.resume_path or settings.data_dir / "resume" / "Resume_Person.pdf")


def set_default(session: Session, number: int) -> None:
    version = session.scalar(select(ResumeVersion).where(ResumeVersion.number == number))
    if version is None:
        raise VersionError("Version not found")
    for other in session.scalars(select(ResumeVersion).where(ResumeVersion.is_default.is_(True))):
        other.is_default = False
    version.is_default = True
    session.commit()


def delete_version(session: Session, number: int, settings: Settings) -> None:
    """Delete a tailored version; if it was the default, v1 becomes the default again."""
    if number == 1:
        raise VersionError("The original resume can't be deleted")
    version = session.scalar(select(ResumeVersion).where(ResumeVersion.number == number))
    if version is None:
        raise VersionError("Version not found")
    path = Path(version.pdf_path)
    was_default = version.is_default
    session.delete(version)
    session.flush()
    if was_default:
        v1 = session.scalar(select(ResumeVersion).where(ResumeVersion.number == 1))
        if v1 is not None:
            v1.is_default = True
    session.commit()
    # Only ever remove files we rendered ourselves, never the uploaded original.
    try:
        if path.is_file() and path.resolve().parent == versions_dir(settings).resolve():
            path.unlink()
    except OSError:
        pass

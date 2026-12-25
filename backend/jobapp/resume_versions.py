"""Numbered resume versions. v1 is the first uploaded resume and is never modified or deleted; later uploads and
AI-written resumes get their own numbers, and one version is the default: the one JobiFy uses."""
from __future__ import annotations

import io
import os
import re
import threading
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import Settings, get_settings
from .models import AppSettings, ResumeVersion


MAX_RESUME_BYTES = 10 * 1024 * 1024
_upload_lock = threading.Lock()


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
    return Path(settings.resume_path or settings.data_dir / "resume" / "resume.pdf")


def base_resume(session: Session, settings: Settings) -> Path | None:
    """The owner's own resume that tailoring starts from: the one in use, or their latest upload while an
    AI-written version is in use."""
    own = [v for v in session.scalars(select(ResumeVersion).order_by(ResumeVersion.is_default.desc(),
                                                                     ResumeVersion.number.desc()))
           if v.content_json is None and v.job_id is None]
    return next((path for v in own if (path := _usable(v)) is not None), settings.resume_path)


def is_readable_pdf(data: bytes) -> bool:
    from pypdf import PdfReader

    if not data.startswith(b"%PDF-"):
        return False
    try:
        return len(PdfReader(io.BytesIO(data)).pages) > 0
    except Exception:  # damaged, or locked with a password
        return False


def _clean_name(file_name: str) -> str:
    """The uploaded file's own name without its folder, ".pdf" or an earlier "_v2"."""
    name = re.split(r"[\\/]", file_name)[-1]
    name = re.sub(r"\.pdf$", "", name, flags=re.I)
    name = re.sub(r"[^\w .()-]", "", name)
    return re.sub(r"_v\d+$", "", name).strip(" .")[:50].strip(" .") or "Resume"


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def add_upload(session: Session, settings: Settings, data: bytes, file_name: str = "") -> int:
    """Keep an uploaded PDF exactly as it is and use it from now on; earlier versions stay. The first is v1."""
    with _upload_lock:
        if not settings.resume_path.is_file():
            _write(settings.resume_path, data)
            seed_v1(session, settings)
            v1 = session.scalar(select(ResumeVersion).where(ResumeVersion.number == 1))
            v1.pdf_path = str(settings.resume_path)
            set_default(session, 1)
            return 1
        number, name = next_number(session), _clean_name(file_name)
        # The number keeps file names apart: LinkedIn offers earlier uploads by name, so a repeated one would send
        # the old resume.
        path = versions_dir(settings) / f"{name}_v{number}.pdf"
        _write(path, data)
        try:
            session.add(ResumeVersion(number=number, label=name, pdf_path=str(path)))
            session.flush()
            set_default(session, number)  # commits
        except Exception:
            session.rollback()
            path.unlink(missing_ok=True)
            raise
        return number


def set_default(session: Session, number: int) -> None:
    version = session.scalar(select(ResumeVersion).where(ResumeVersion.number == number))
    if version is None:
        raise VersionError("Version not found")
    for other in session.scalars(select(ResumeVersion).where(ResumeVersion.is_default.is_(True))):
        other.is_default = False
    version.is_default = True
    session.commit()


def delete_version(session: Session, number: int, settings: Settings) -> None:
    """Delete a version; if it was the default, the latest uploaded resume (v1 at the earliest) takes its place."""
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
        own = [v for v in session.scalars(select(ResumeVersion).order_by(ResumeVersion.number.desc()))
               if v.number == 1 or (v.content_json is None and v.job_id is None)]
        if (latest := next((v for v in own if _usable(v)), own[-1] if own else None)) is not None:
            latest.is_default = True
    session.commit()
    # Only ever remove files in our own versions folder, never the first resume.
    try:
        if path.is_file() and path.resolve().parent == versions_dir(settings).resolve():
            path.unlink()
    except OSError:
        pass

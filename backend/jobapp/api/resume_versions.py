from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from jobapp.auth import require_owner
from jobapp.db import get_session
from jobapp.models import Job, ResumeVersion
from jobapp.resume_versions import VersionError, delete_version, set_default

router = APIRouter(prefix="/api/resume/versions", tags=["resume"], dependencies=[Depends(require_owner)])


def _get(session: Session, number: int) -> ResumeVersion:
    version = session.scalar(select(ResumeVersion).where(ResumeVersion.number == number))
    if version is None:
        raise HTTPException(status_code=404, detail="Version not found")
    return version


@router.get("")
def list_versions(session: Session = Depends(get_session)) -> list[dict]:
    rows = session.execute(select(ResumeVersion, Job).outerjoin(Job, Job.id == ResumeVersion.job_id)
                           .order_by(ResumeVersion.number)).all()
    return [{"number": v.number, "label": v.label, "job_id": v.job_id,
             "job_title": job.title if job else None, "company": job.company if job else None,
             "created_at": v.created_at, "is_default": v.is_default, "provider": v.provider, "model": v.model}
            for v, job in rows]


@router.get("/{number}/pdf")
def version_pdf(number: int, session: Session = Depends(get_session)) -> FileResponse:
    from pathlib import Path

    path = Path(_get(session, number).pdf_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Resume file not found")
    return FileResponse(path, media_type="application/pdf", filename=f"resume-v{number}.pdf",
                        content_disposition_type="inline")


@router.post("/{number}/default", status_code=204)
def make_default(number: int, session: Session = Depends(get_session)) -> Response:
    _get(session, number)
    set_default(session, number)
    return Response(status_code=204)


@router.delete("/{number}", status_code=204)
def remove_version(number: int, request: Request, session: Session = Depends(get_session)) -> Response:
    _get(session, number)
    try:
        delete_version(session, number, request.app.state.settings)
    except VersionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return Response(status_code=204)

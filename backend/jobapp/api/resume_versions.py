import asyncio
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from jobapp import resume_versions, tailor
from jobapp.auth import require_owner
from jobapp.db import get_session
from jobapp.models import Job, ResumeVersion
from jobapp.resume_versions import VersionError, add_upload, delete_version, is_readable_pdf, set_default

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


def _has_text(data: bytes) -> bool:
    try:
        return bool(tailor.extract_text(data))
    except Exception:
        return False


async def read_resume(request: Request) -> bytes:
    """The PDF in the request's body, checked but unchanged."""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > resume_versions.MAX_RESUME_BYTES:
            raise HTTPException(status_code=413, detail="The resume must be smaller than 10 MB")
    if not await asyncio.to_thread(is_readable_pdf, bytes(data)):
        raise HTTPException(status_code=400, detail="That isn't a PDF JobiFy can open. Save your resume as PDF, "
                            "without a password, and choose it again.")
    return bytes(data)


@router.post("", status_code=201)
async def upload(request: Request, session: Session = Depends(get_session)) -> dict:
    """A new resume from the owner's phone or computer. `readable` is False for a scan: a PDF without text."""
    data = await read_resume(request)
    number = add_upload(session, request.app.state.settings, data, unquote(request.headers.get("x-file-name", "")))
    return {"number": number, "readable": await asyncio.to_thread(_has_text, data)}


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

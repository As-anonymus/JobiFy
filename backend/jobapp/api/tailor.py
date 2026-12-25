"""Per-job AI resume tailoring: generate a draft, preview its PDF, save it as a numbered version."""
from __future__ import annotations

import asyncio
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import Response as RawResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from jobapp import tailor
from jobapp.ai import AIError, configured_client
from jobapp.api.connections import CONNECT_AI_HINT
from jobapp.auth import require_owner
from jobapp.db import get_session
from jobapp.models import Application, AppSettings, ResumeVersion
from jobapp.resume_versions import base_resume, next_number, versions_dir
from jobapp.tailor import DEFAULT_TAILOR_PROMPT, LONGER_THAN_ONE_PAGE, TailorError, ResumeDoc

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["tailor"], dependencies=[Depends(require_owner)])

DRAFT_TTL_S = 30 * 60
MAX_PROMPT_CHARS = 8000
MAX_DRAFTS = 10
_save_lock = threading.Lock()
CHOOSE_MODEL_HINT = "Choose a model in Profile › Email & AI"
EXPIRED = "Draft expired — generate again"


def _now() -> float:
    return time.monotonic()


@dataclass
class Draft:
    job_id: int
    label: str
    doc: ResumeDoc
    pdf: bytes
    prompt: str
    provider: str | None
    model: str | None
    created: float = field(default_factory=_now)


class PromptIn(BaseModel):
    prompt: str | None = None


class TailorIn(BaseModel):
    prompt: str | None = None


def _app_settings(session: Session) -> AppSettings:
    row = session.get(AppSettings, 1)
    if row is None:
        row = AppSettings(id=1)
        session.add(row)
        session.flush()
    return row


def _drafts(request: Request) -> dict[str, Draft]:
    drafts: dict[str, Draft] = request.app.state.tailor_drafts
    for key in [k for k, d in drafts.items() if _now() - d.created > DRAFT_TTL_S]:
        del drafts[key]
    return drafts


def _draft(request: Request, draft_id: str) -> Draft:
    draft = _drafts(request).get(draft_id)
    if draft is None:
        raise HTTPException(status_code=410, detail=EXPIRED)
    return draft


@router.get("/resume/prompt")
def get_prompt(session: Session = Depends(get_session)) -> dict:
    saved = _app_settings(session).tailor_prompt
    return {"prompt": saved or DEFAULT_TAILOR_PROMPT, "is_default": not saved}


@router.put("/resume/prompt", status_code=204)
def put_prompt(body: PromptIn, session: Session = Depends(get_session)) -> Response:
    prompt = body.prompt.strip() if body.prompt is not None else None
    if prompt is not None and not (0 < len(prompt) <= MAX_PROMPT_CHARS):
        raise HTTPException(status_code=422, detail=f"Prompt must be 1-{MAX_PROMPT_CHARS} characters")
    _app_settings(session).tailor_prompt = prompt
    session.commit()
    return Response(status_code=204)


def _original_text(request: Request, path: Path | None) -> str:
    if path is None or not path.is_file():
        raise HTTPException(status_code=404, detail="Resume not found")
    stamp = (str(path), path.stat().st_mtime_ns)
    cached = getattr(request.app.state, "resume_text", None)
    if cached and cached[0] == stamp:
        return cached[1]
    try:
        text = tailor.extract_text(path)
    except Exception:
        raise HTTPException(status_code=422, detail="Couldn't read the resume PDF") from None
    request.app.state.resume_text = (stamp, text)
    return text


@router.post("/jobs/{app_id}/tailor")
async def generate(app_id: int, request: Request, body: TailorIn | None = None,
                   session: Session = Depends(get_session)) -> dict:
    application = session.get(Application, app_id)
    if application is None:
        raise HTTPException(status_code=404, detail="Job not found")
    client = configured_client(session, getattr(request.app.state, "ai_http", None))
    if client is None:
        raise HTTPException(status_code=409, detail=CONNECT_AI_HINT)
    if not client.model:
        raise HTTPException(status_code=409, detail=CHOOSE_MODEL_HINT)
    job = application.job
    prompt = ((body.prompt if body else None) or _app_settings(session).tailor_prompt or DEFAULT_TAILOR_PROMPT).strip()
    if len(prompt) > MAX_PROMPT_CHARS:
        raise HTTPException(status_code=422, detail=f"Prompt must be at most {MAX_PROMPT_CHARS} characters")
    original = await asyncio.to_thread(_original_text, request, base_resume(session, request.app.state.settings))
    system, user = tailor.build_messages(prompt, original, job)
    try:
        reply = await client.complete(system, user)
        doc = tailor.parse_doc(reply)
    except (AIError, TailorError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None

    warnings = tailor.unsupported(original, doc)
    try:
        browser = await request.app.state.browser.render_browser()
        pdf = await tailor.render_pdf(doc, browser)
        if await asyncio.to_thread(tailor.page_count, pdf) > 1:
            warnings.append(LONGER_THAN_ONE_PAGE)
    except Exception:
        log.exception("resume render failed")
        raise HTTPException(status_code=500, detail="Couldn't render the resume PDF") from None

    draft_id = uuid.uuid4().hex
    drafts = _drafts(request)  # purges expired drafts
    while len(drafts) >= MAX_DRAFTS:
        del drafts[min(drafts, key=lambda k: drafts[k].created)]
    drafts[draft_id] = Draft(job_id=job.id, label=f"{job.title} @ {job.company}", doc=doc, pdf=pdf,
                                       prompt=prompt, provider=client.provider, model=client.model)
    return {"draft_id": draft_id, "warnings": warnings, "changed": tailor.changed_bullets(original, doc),
            "pdf_url": f"/api/tailor/drafts/{draft_id}/pdf"}


@router.get("/tailor/drafts/{draft_id}/pdf")
def draft_pdf(draft_id: str, request: Request) -> RawResponse:
    draft = _draft(request, draft_id)
    return RawResponse(draft.pdf, media_type="application/pdf",
                       headers={"Content-Disposition": 'inline; filename="tailored-resume.pdf"'})


@router.post("/tailor/drafts/{draft_id}/save")
def save_draft(draft_id: str, request: Request, session: Session = Depends(get_session)) -> dict:
    """Idempotent: saving a draft again returns the same version number."""
    saved: dict[str, int] = request.app.state.tailor_saved
    with _save_lock:
        if draft_id in saved:
            return {"number": saved[draft_id]}
        draft = _draft(request, draft_id)
        if session.scalar(select(Application.id).where(Application.job_id == draft.job_id)) is None:
            raise HTTPException(status_code=410, detail=EXPIRED)
        number = next_number(session)
        folder = versions_dir(request.app.state.settings)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"v{number}.pdf"
        path.write_bytes(draft.pdf)  # exactly the bytes that were previewed
        try:
            session.add(ResumeVersion(number=number, label=draft.label, job_id=draft.job_id, provider=draft.provider,
                                      model=draft.model, prompt=draft.prompt, content_json=draft.doc.model_dump(),
                                      pdf_path=str(path)))
            session.commit()
        except Exception:
            session.rollback()
            path.unlink(missing_ok=True)
            raise
        saved[draft_id] = number
        request.app.state.tailor_drafts.pop(draft_id, None)
    return {"number": number}


@router.delete("/tailor/drafts/{draft_id}", status_code=204)
def discard_draft(draft_id: str, request: Request) -> Response:
    _drafts(request).pop(draft_id, None)
    return Response(status_code=204)

import logging
from dataclasses import asdict

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from jobapp import history
from jobapp.api.schemas import HistoryBody
from jobapp.auth import require_owner
from jobapp.db import get_session
from jobapp.resume_versions import resume_for
from jobapp.tailor import extract_text

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/history", tags=["history"], dependencies=[Depends(require_owner)])


def _out(h: history.History) -> dict:
    return {"work": [asdict(w) for w in h.work], "education": [asdict(e) for e in h.education]}


@router.get("")
def read(session: Session = Depends(get_session)) -> dict:
    return _out(history.load(session))


@router.put("")
def replace(body: HistoryBody, session: Session = Depends(get_session)) -> dict:
    history.save(session, history.History(tuple(history.Work(**w.model_dump()) for w in body.work),
                                          tuple(history.Education(**e.model_dump()) for e in body.education)))
    session.commit()
    return _out(history.load(session))


@router.get("/suggestions")
def suggestions(request: Request, session: Session = Depends(get_session)) -> dict:
    """Entries read from the default resume, for the owner to check. Nothing is saved."""
    try:
        return _out(history.suggest(extract_text(resume_for(session, None, request.app.state.settings))))
    except Exception as e:  # no resume, or one that cannot be read: an empty form is still usable
        log.info("history suggestions: the resume could not be read (%s)", type(e).__name__)
        return _out(history.History())

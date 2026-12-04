from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from jobapp.api.schemas import AnswerIn, AnswerOut
from jobapp.auth import require_owner
from jobapp.db import get_session
from jobapp.models import AnswerEntry

router = APIRouter(prefix="/api/answers", tags=["answers"], dependencies=[Depends(require_owner)])


def _get(session: Session, answer_id: int) -> AnswerEntry:
    entry = session.get(AnswerEntry, answer_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Answer not found")
    return entry


@router.get("", response_model=list[AnswerOut])
def list_answers(q: str = "", session: Session = Depends(get_session)):
    entries = session.scalars(select(AnswerEntry).order_by(AnswerEntry.id)).all()
    needle = q.strip().lower()
    if needle:
        entries = [e for e in entries if needle in e.label.lower() or any(needle in a.lower() for a in e.aliases or [])]
    return entries


@router.post("", response_model=AnswerOut, status_code=201)
def create_answer(body: AnswerIn, session: Session = Depends(get_session)):
    entry = AnswerEntry(**body.model_dump())
    session.add(entry)
    session.commit()
    return entry


@router.put("/{answer_id}", response_model=AnswerOut)
def update_answer(answer_id: int, body: AnswerIn, session: Session = Depends(get_session)):
    entry = _get(session, answer_id)
    for key, value in body.model_dump().items():
        setattr(entry, key, value)
    session.commit()
    return entry


@router.delete("/{answer_id}", status_code=204)
def delete_answer(answer_id: int, session: Session = Depends(get_session)):
    session.delete(_get(session, answer_id))
    session.commit()
    return Response(status_code=204)

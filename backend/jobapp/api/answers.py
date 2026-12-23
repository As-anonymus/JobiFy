from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from jobapp.api.schemas import AnswerIn, AnswerOut
from jobapp.auth import require_owner
from jobapp.db import get_session
from jobapp import topics, wanted
from jobapp.answers import Question, _is_number as is_number
from jobapp.bank_similar import merge, similar_pairs, suggest
from jobapp.models import AnswerEntry, AnswerPairDismissal
from jobapp.timeutil import now_utc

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


class PairIn(BaseModel):
    keep_id: int
    drop_id: int


class SuggestIn(BaseModel):
    text: str
    kind: str = "text"
    options: list[str] = []


def _http(request: Request):
    return getattr(request.app.state, "ai_http", None)


@router.get("/similar")
async def similar(request: Request, session: Session = Depends(get_session)) -> list[dict]:
    """Entries that look like the same question: by wording (synonyms) or by meaning (the local model)."""
    entries = list(session.scalars(select(AnswerEntry).order_by(AnswerEntry.id)))
    dismissed = {(d.a_id, d.b_id) for d in session.scalars(select(AnswerPairDismissal))}
    pairs = await similar_pairs(entries, dismissed, _http(request))
    return [{"a": AnswerOut.model_validate(p["a"]).model_dump(mode="json"),
             "b": AnswerOut.model_validate(p["b"]).model_dump(mode="json"),
             "how": p["how"], "score": p["score"]} for p in pairs[:40]]


@router.post("/merge", response_model=AnswerOut)
def merge_answers(body: PairIn, session: Session = Depends(get_session)):
    """One entry for both: the dropped one's wordings become the kept one's aliases; its answer stays."""
    if body.keep_id == body.drop_id:
        raise HTTPException(status_code=422, detail="Choose two different answers")
    keep, drop = _get(session, body.keep_id), _get(session, body.drop_id)
    merge(keep, drop)
    session.execute(delete(AnswerPairDismissal).where(
        or_(AnswerPairDismissal.a_id == drop.id, AnswerPairDismissal.b_id == drop.id)))
    session.delete(drop)
    session.commit()
    return keep


@router.post("/not-same", status_code=204)
def not_same(body: PairIn, session: Session = Depends(get_session)) -> Response:
    a, b = sorted((_get(session, body.keep_id).id, _get(session, body.drop_id).id))
    if session.scalar(select(AnswerPairDismissal).where(AnswerPairDismissal.a_id == a, AnswerPairDismissal.b_id == b)) is None:
        session.add(AnswerPairDismissal(a_id=a, b_id=b))
        session.commit()
    return Response(status_code=204)


@router.post("/suggest")
async def suggest_answer(body: SuggestIn, request: Request, session: Session = Depends(get_session)) -> dict:
    """A saved answer that probably fits a new question: {"entry_id", "label", "value", "how"} or {}. `topic`: a
    common question the owner may answer once for every wording (topics.py), when it is not confirmed yet."""
    q = Question(body.text, body.kind, tuple(body.options))
    hit = await suggest(list(session.scalars(select(AnswerEntry))), q, _http(request))
    topic = topics.for_question(session, q)
    more = {"topic": {"key": topic, "label": topics.TOPICS[topic]}} if topic and topic not in topics.confirmed(session) else {}
    if hit is None:
        return more
    entry, resolved, how = hit
    value = list(resolved.value) if isinstance(resolved.value, tuple) else resolved.value
    return {"entry_id": entry.id, "label": entry.label, "value": value, "how": how, **more}


class TopicIn(BaseModel):
    topic: str
    answer: str  # Yes | No | "" (ask me each time)


@router.get("/topics")
def list_topics(session: Session = Depends(get_session)) -> list[dict]:
    """The common questions answered in any wording, with the owner's confirmed answer ("" when not confirmed)."""
    said = topics.confirmed(session)
    return [{"topic": k, "label": label, "answer": said.get(k, "")} for k, label in topics.TOPICS.items()]


@router.put("/topics")
def set_topic(body: TopicIn, session: Session = Depends(get_session)) -> list[dict]:
    try:
        topics.confirm(session, body.topic, body.answer)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    session.commit()
    return list_topics(session)


class MissingIn(BaseModel):
    label: str = Field(min_length=1, max_length=wanted.MAX_LABEL)
    kind: str = "text"
    options: list[str] = []
    answer: str = Field(default="", max_length=2000)


@router.get("/missing")
def missing(session: Session = Depends(get_session)) -> list[dict]:
    """Questions company forms ask that have no saved answer yet."""
    return wanted.missing(session, now_utc())


@router.post("/missing")
def answer_missing(body: MissingIn, session: Session = Depends(get_session)) -> list[dict]:
    q, answer = Question(body.label, body.kind, tuple(body.options)), body.answer.strip()
    if not answer:
        raise HTTPException(status_code=422, detail="Type an answer first")
    if body.kind == "number" and not is_number(answer):
        raise HTTPException(status_code=422, detail="This one needs a number")
    wanted.save(session, q, answer)
    return wanted.missing(session, now_utc())


@router.post("/missing/dismiss")
def dismiss_missing(body: MissingIn, session: Session = Depends(get_session)) -> list[dict]:
    wanted.dismiss(session, body.label, now_utc())
    return wanted.missing(session, now_utc())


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

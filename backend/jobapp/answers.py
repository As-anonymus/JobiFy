"""Answer bank: resolve portal questions from saved answers (aliases first, then rapidfuzz)."""
import re
from dataclasses import dataclass

from rapidfuzz import fuzz, process
from sqlalchemy.orm import Session

from .models import AnswerEntry

ALIAS_MIN_LEN = 3
FUZZY_MIN = 90
CHOICE_MIN = 85
_YES = {"yes", "y", "true", "ok"}
_NO = {"no", "n", "false"}


@dataclass(frozen=True)
class Question:
    text: str
    kind: str = "text"  # text | number | choice | multi
    options: tuple[str, ...] = ()


@dataclass(frozen=True)
class Resolved:
    entry_id: int
    value: str | tuple[str, ...]


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def _is_number(s: str) -> bool:
    try:
        float(s.strip())
    except ValueError:
        return False
    return True


def _map_option(answer: str, options: tuple[str, ...]) -> str | None:
    a = answer.strip()
    for opt in options:
        if opt.lower() == a.lower():
            return opt
    word = a.lower()
    target = "yes" if word in _YES else "no" if word in _NO else None
    if target:
        for opt in options:
            if opt.lower() == target:
                return opt
    if options:
        hit = process.extractOne(a, options, scorer=fuzz.WRatio)
        if hit and hit[1] >= CHOICE_MIN:
            return hit[0]
    return None


class AnswerBank:
    def __init__(self, entries: list[AnswerEntry]):
        self._entries = list(entries)

    def match(self, q: Question, include_blank: bool = False) -> AnswerEntry | None:
        """Best entry for the question by alias then fuzzy label/alias, ignoring kind constraints."""
        text = norm(q.text)
        if not text:
            return None
        padded = f" {text} "
        best, best_len = None, 0
        candidates = [e for e in self._entries if include_blank or e.answer.strip()]
        for e in candidates:
            for alias in e.aliases or []:
                n = norm(alias)
                if len(n) >= ALIAS_MIN_LEN and f" {n} " in padded and len(n) > best_len:
                    best, best_len = e, len(n)
        if best:
            return best
        best_score = 0.0
        for e in candidates:
            for name in [e.label, *(e.aliases or [])]:
                n = norm(name)
                score = fuzz.token_set_ratio(text, n) if n else 0
                if score >= FUZZY_MIN and score > best_score:
                    best, best_score = e, score
        return best

    def resolve(self, q: Question) -> Resolved | None:
        e = self.match(q)
        if e is None:
            return None
        answer = e.answer.strip()
        if e.kind == "number":
            return Resolved(e.id, answer) if _is_number(answer) else None
        if q.kind == "multi":
            parts = [p.strip() for p in answer.split(",") if p.strip()]
            mapped = [_map_option(p, q.options) for p in parts]
            if not parts or any(m is None for m in mapped):
                return None
            return Resolved(e.id, tuple(mapped))
        if q.kind == "choice" or e.kind == "choice":
            opt = _map_option(answer, q.options)
            return Resolved(e.id, opt) if opt else None
        return Resolved(e.id, answer)


def record_answer(session: Session, q: Question, answer: str) -> AnswerEntry:
    entries = list(session.query(AnswerEntry))
    entry = AnswerBank(entries).match(q, include_blank=True)
    if entry is not None:
        entry.answer = answer
        if q.text not in (entry.aliases or []):
            entry.aliases = [*(entry.aliases or []), q.text]
    else:
        kind = "choice" if q.kind in ("choice", "multi") else "number" if q.kind == "number" else "text"
        entry = AnswerEntry(label=q.text, answer=answer, aliases=[q.text], kind=kind)
        session.add(entry)
    session.commit()
    return entry

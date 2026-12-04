"""Answer bank: resolve portal questions from saved answers (aliases first, then rapidfuzz)."""
import re
from dataclasses import dataclass

from rapidfuzz import fuzz, process
from sqlalchemy.orm import Session

from .models import AnswerEntry

ALIAS_MIN_LEN = 3
FUZZY_MIN = 90
CHOICE_MIN = 85
CHOICE_MARGIN = 5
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


def _digits(s: str) -> list[str]:
    return re.findall(r"\d+", s)


def _map_option(answer: str, options: tuple[str, ...]) -> str | None:
    """Map a saved answer to one option, or None when unsure (ask the owner)."""
    a = norm(answer)
    if not a or not options:
        return None
    normed = [norm(o) for o in options]
    for opt, n in zip(options, normed):
        if n == a:
            return opt
    target = "yes" if a in _YES else "no" if a in _NO else None
    if target:
        for opt, n in zip(options, normed):
            if n == target:
                return opt
        return None
    if len(a) <= 3:
        return None
    ranked = process.extract(a, normed, scorer=fuzz.WRatio, limit=2)
    best = ranked[0]
    if best[1] < CHOICE_MIN or _digits(a) != _digits(normed[best[2]]):
        return None
    if len(ranked) > 1 and best[1] - ranked[1][1] < CHOICE_MARGIN:
        return None
    return options[best[2]]


class AnswerBank:
    def __init__(self, entries: list[AnswerEntry]):
        self._entries = list(entries)

    def match_how(self, q: Question, include_blank: bool = False) -> tuple[AnswerEntry, str] | None:
        """Best entry and how it matched ("alias" or "fuzzy"); None when absent or ambiguous."""
        text = norm(q.text)
        if not text:
            return None
        padded = f" {text} "
        candidates = [e for e in self._entries if include_blank or e.answer.strip()]
        alias_best: dict[int, tuple[AnswerEntry, int]] = {}
        for e in candidates:
            for alias in e.aliases or []:
                n = norm(alias)
                if len(n) >= ALIAS_MIN_LEN and f" {n} " in padded:
                    if e.id not in alias_best or len(n) > alias_best[e.id][1]:
                        alias_best[e.id] = (e, len(n))
        if alias_best:
            top = max(length for _, length in alias_best.values())
            winners = [e for e, length in alias_best.values() if length == top]
            return (winners[0], "alias") if len(winners) == 1 else None
        if len(text.split()) < 2:
            return None
        scores: dict[int, tuple[AnswerEntry, float]] = {}
        for e in candidates:
            for name in [e.label, *(e.aliases or [])]:
                n = norm(name)
                if len(n) < ALIAS_MIN_LEN:
                    continue
                score = fuzz.token_sort_ratio(text, n)
                if score >= FUZZY_MIN and (e.id not in scores or score > scores[e.id][1]):
                    scores[e.id] = (e, score)
        if not scores:
            return None
        top = max(score for _, score in scores.values())
        winners = [e for e, score in scores.values() if score == top]
        return (winners[0], "fuzzy") if len(winners) == 1 else None

    def match(self, q: Question, include_blank: bool = False) -> AnswerEntry | None:
        hit = self.match_how(q, include_blank)
        return hit[0] if hit else None

    def resolve(self, q: Question) -> Resolved | None:
        e = self.match(q, include_blank=True)
        if e is None or not e.answer.strip():
            return None
        answer = e.answer.strip()
        if q.kind == "multi":
            parts = [p.strip() for p in answer.split(",") if p.strip()]
            mapped = [_map_option(p, q.options) for p in parts]
            if not parts or any(m is None for m in mapped):
                return None
            return Resolved(e.id, tuple(mapped))
        if q.kind == "choice" or e.kind == "choice":
            opt = _map_option(answer, q.options)
            return Resolved(e.id, opt) if opt else None
        if e.kind == "number":
            return Resolved(e.id, answer) if _is_number(answer) else None
        return Resolved(e.id, answer)


def record_answer(session: Session, q: Question, answer: str) -> AnswerEntry:
    entries = list(session.query(AnswerEntry))
    hit = AnswerBank(entries).match_how(q, include_blank=True)
    # A fuzzy-only match must not overwrite an answer the owner already gave.
    if hit is not None and not (hit[1] == "fuzzy" and hit[0].answer.strip()):
        entry = hit[0]
        entry.answer = answer
        padded = f" {norm(q.text)} "
        known = any(f" {norm(a)} " in padded for a in entry.aliases or [] if norm(a))
        if not known and q.text not in (entry.aliases or []):
            entry.aliases = [*(entry.aliases or []), q.text]
    else:
        kind = "choice" if q.kind in ("choice", "multi") else "number" if q.kind == "number" else "text"
        entry = AnswerEntry(label=q.text, answer=answer, aliases=[q.text], kind=kind)
        session.add(entry)
    session.commit()
    return entry

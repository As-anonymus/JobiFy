"""Answer bank: resolve portal questions from saved answers (aliases first, then rapidfuzz)."""
import re
from dataclasses import dataclass

from rapidfuzz import fuzz, process
from sqlalchemy import select
from sqlalchemy.orm import Session

from .history import History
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
    kind: str = "text"  # text | number | choice | multi | date (options: ("date"|"month"|"year",))
    options: tuple[str, ...] = ()


@dataclass(frozen=True)
class Resolved:
    entry_id: int | None  # None: a confirmed topic (topics.py), not a saved question
    value: str | tuple[str, ...]


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


# The same thing written differently: each variant (normalised) becomes its canonical form before
# matching, so "GEN AI", "GenAI" and "Generative AI" are one question. Only true synonyms: never two
# skills, cities or countries joined (2026-12-16: 204 bank entries, many of them such variants).
SYNONYMS = {
    "genai": ("generative artificial intelligence", "generative ai", "gen ai", "genai"),
    "llm": ("large language models", "large language model", "llms"),
    "nlp": ("natural language processing",),
    "rag": ("retrieval augmented generation",),
    "ai": ("artificial intelligence",),
    "ml": ("machine learning",),
    "mlops": ("ml ops",),
    "data science": ("datascience",),
    "fastapi": ("fast api",),
    "current ctc": ("cctc",),
    "expected ctc": ("ectc",),
    "bengaluru": ("bangalore",),
    "gurugram": ("gurgaon",),
}
_VARIANT = {v: c for c, vs in SYNONYMS.items() for v in vs}
_VARIANT_RE = re.compile(r"\b(" + "|".join(re.escape(v) for v in sorted(_VARIANT, key=len, reverse=True)) + r")\b")


def canon(s: str) -> str:
    """norm() with every synonym replaced by its canonical form: the key questions are matched on."""
    return _VARIANT_RE.sub(lambda m: _VARIANT[m.group(1)], norm(s))


_NUM = r"(\d+(?:\.\d+)?)"
_RANGES = (
    (re.compile(_NUM + r"\s*(?:-|–|to)\s*" + _NUM), lambda a, b=None: (float(a), float(b))),
    (re.compile(r"(?:less than|under|below|up to|upto|<)\s*" + _NUM), lambda a: (0.0, float(a))),
    (re.compile(r"(?:more than|over|above|>)\s*" + _NUM), lambda a: (float(a), float("inf"))),
    (re.compile(_NUM + r"\s*(?:\+|or more|and above)"), lambda a: (float(a), float("inf"))),
)


def _option_range(option: str) -> tuple[float, float] | None:
    text = option.lower().replace(",", "")
    for pattern, build in _RANGES:
        if m := pattern.search(text):
            return build(*m.groups())
    return None


def _range_option(value: float, options: tuple[str, ...]) -> str | None | bool:
    """The one option whose range holds the number; None when none or several do (ask the owner);
    False when no option is a range at all (the caller goes on with its other rules)."""
    ranges = [_option_range(o) for o in options]
    if not any(ranges):
        return False
    hits = [o for o, r in zip(options, ranges) if r and r[0] <= value <= r[1]]
    return hits[0] if len(hits) == 1 else None


def _is_number(s: str) -> bool:
    try:
        float(s.strip())
    except ValueError:
        return False
    return True


def _digits(s: str) -> list[str]:
    return re.findall(r"\d+", s)


def map_option(answer: str, options: tuple[str, ...]) -> str | None:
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
    if _is_number(answer):  # "30" days picks "0 to 30 days"; one shared edge or no fit: ask
        picked = _range_option(float(answer), options)
        if picked is not False:
            return picked
    if len(a) <= 3:
        return None
    ranked = process.extract(a, normed, scorer=fuzz.WRatio, limit=2)
    best = ranked[0]
    if best[1] < CHOICE_MIN or _digits(a) != _digits(normed[best[2]]):
        return None
    if len(ranked) > 1 and best[1] - ranked[1][1] < CHOICE_MARGIN:
        return None
    return options[best[2]]


# Words that never decide what a question is about: question phrasing, politeness, prepositions and
# the unit the experience seed is kept in. Anything else in a question (a skill, a country, a unit
# such as "months" or "lakhs") must be covered by the entry, or the entry does not answer it.
_FILLER = frozenset("""
a an the is are am was were be been you your yours do does did have has had what which how many much
please kindly mention enter provide share specify state tell let know i me my
in of to for on at as per with by from and or if any can could will would should
willing open ready able comfortable okay ok
years year yrs yr
annum p pa annually yearly lac lacs lakh lakhs laks lpa inr rs rupee rupees
""".split())  # never "us": it is a country in "work in the US"
TOKEN_MIN = 85  # per-token similarity in fuzzy matches (plurals, -ise/-ize)


def content_tokens(text: str) -> frozenset[str]:
    """The tokens of a (normalised) question that decide what it asks."""
    return frozenset(t for t in canon(text).split() if t not in _FILLER)


def _aligned(a: frozenset[str], b: frozenset[str]) -> bool:
    """Every content token on each side has a near-identical token on the other side."""
    def covered(xs, ys):
        return all(any(x == y or fuzz.ratio(x, y) >= TOKEN_MIN for y in ys) for x in xs)
    return bool(a) and bool(b) and covered(a, b) and covered(b, a)


class AnswerBank:
    def __init__(self, entries: list[AnswerEntry], history: History | None = None, topics=None):
        self._entries = list(entries)
        self.history = history or History()  # the owner's jobs and schools (Workday's My Experience)
        self.topics = topics  # topics.Topics: the confirmed common answers and this job's company and place, or None

    def match_how(self, q: Question, include_blank: bool = False) -> tuple[AnswerEntry, str] | None:
        """Best entry and how it matched ("alias" or "fuzzy"); None when absent or ambiguous.

        An alias counts only when it appears in the question AND covers every content token of the
        question, so "years of experience in Python" is never answered by a generic "experience"
        entry. A fuzzy match needs token-level agreement on top of the overall score, for the same
        reason ("...in Kubernetes" is not "...in Python")."""
        text = canon(q.text)
        if not text:
            return None
        content = content_tokens(text)
        if not content:
            # Every word is filler (e.g. "State"): only an entry whose label or alias is exactly the
            # question answers it, never a fuzzy or partial match.
            hit = self.match_exact(q, include_blank) if len(text) >= ALIAS_MIN_LEN else None
            return (hit, "alias") if hit is not None else None
        padded = f" {text} "
        candidates = [e for e in self._entries if include_blank or e.answer.strip()]
        alias_best: dict[int, tuple[AnswerEntry, int]] = {}
        for e in candidates:
            for alias in e.aliases or []:
                n = canon(alias)
                if len(n) >= ALIAS_MIN_LEN and f" {n} " in padded and content <= set(n.split()):
                    if e.id not in alias_best or len(n) > alias_best[e.id][1]:
                        alias_best[e.id] = (e, len(n))
        if alias_best:
            top = max(length for _, length in alias_best.values())
            # Equal-length aliases (e.g. a duplicate left by older code): the newest entry wins, so
            # a tie never sends the same question back to the owner forever.
            winners = [e for e, length in alias_best.values() if length == top]
            return max(winners, key=lambda e: e.id or 0), "alias"
        if len(text.split()) < 2:
            return None
        scores: dict[int, tuple[AnswerEntry, float]] = {}
        for e in candidates:
            for name in [e.label, *(e.aliases or [])]:
                n = canon(name)
                if len(n) < ALIAS_MIN_LEN or not _aligned(content, content_tokens(n)):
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

    def match_exact(self, q: Question, include_blank: bool = False) -> AnswerEntry | None:
        """The entry whose label or an alias, normalised, IS the whole question (the newest on a tie).
        No alias-subset and no fuzzy match: used for consent-like items whose wording differs per company."""
        key = canon(q.text)
        hits = [e for e in self._entries
                if same_question(e, key) and (include_blank or (e.answer or "").strip())]
        return max(hits, key=lambda e: e.id or 0) if hits else None

    def resolve(self, q: Question, exact_only: bool = False) -> Resolved | None:
        e = self.match_exact(q, include_blank=True) if exact_only else self.match(q, include_blank=True)
        return value_for(e, q) if e is not None else None


def value_for(e: AnswerEntry, q: Question) -> Resolved | None:
    """The entry's saved answer in the shape `q` needs (an option, a number, a list); None when it doesn't fit."""
    if not e.answer.strip():
        return None
    answer = e.answer.strip()
    if q.kind == "multi":
        parts = [p.strip() for p in answer.split(",") if p.strip()]
        mapped = [map_option(p, q.options) for p in parts]
        if not parts or any(m is None for m in mapped):
            return None
        return Resolved(e.id, tuple(mapped))
    # A list answer for a type-in question (no options to match) is used as written (live Naukri
    # 2026-12-15: a question saved from a list, then asked as text, was re-asked forever).
    if q.kind == "choice" or (e.kind == "choice" and q.options):
        opt = map_option(answer, q.options)
        return Resolved(e.id, opt) if opt else None
    if q.kind == "number" or e.kind == "number":
        return Resolved(e.id, answer) if _is_number(answer) else None
    return Resolved(e.id, answer)


DATE_KINDS = ("date", "month", "year")
ISO_DATE = {"date": re.compile(r"\d{4}-\d{2}-\d{2}"), "month": re.compile(r"\d{4}-\d{2}"), "year": re.compile(r"\d{4}")}


def date_kind(q: Question) -> str:
    """A date question's granularity, which is also its answer entry's kind: date | month | year."""
    return q.options[0] if q.options and q.options[0] in DATE_KINDS else "date"


def valid_date_answer(q: Question, answer: str) -> bool:
    """The phone's answer to a date question: ISO of the question's granularity (YYYY-MM-DD, YYYY-MM, YYYY)."""
    return bool(ISO_DATE[date_kind(q)].fullmatch((answer or "").strip()))


def same_question(entry: AnswerEntry, key: str) -> bool:
    """`key` (a normalised question) is this entry's own question: its label or one of its aliases."""
    return bool(key) and (canon(entry.label) == key or any(canon(a) == key for a in entry.aliases or []))


def record_answer(session: Session, q: Question, answer: str) -> AnswerEntry:
    """Save the owner's answer to `q` without committing (the caller commits once).

    - The same question (its normalised text equals an entry's label or alias): that entry is
      updated, even when filled. The owner is re-answering it, e.g. because the saved "30 days"
      did not map to the portal's options. The newest such entry wins.
    - Otherwise a blank entry is filled only when it matches the question (an alias covering every
      content token of it, or a token-aligned fuzzy match), so a seeded entry only takes an answer
      for the question it is about. A filled entry is never overwritten by a different question.
    - Otherwise the answer becomes its own entry, keyed by the whole question."""
    entries = list(session.scalars(select(AnswerEntry)))
    key = canon(q.text)
    same = [e for e in entries if same_question(e, key)]
    if same:
        entry = max(same, key=lambda e: e.id or 0)
        entry.answer = answer
        if q.kind == "date":  # round 7: the bank editor shows the same picker
            entry.kind = date_kind(q)
        session.flush()
        return entry
    hit = AnswerBank(entries).match_how(q, include_blank=True)
    if hit is not None and not hit[0].answer.strip():
        entry = hit[0]
        entry.answer = answer
        if hit[1] == "fuzzy" and key not in [canon(a) for a in entry.aliases or []]:
            entry.aliases = [*(entry.aliases or []), key]
    else:
        kind = ("choice" if q.kind in ("choice", "multi") else "number" if q.kind == "number"
                else date_kind(q) if q.kind == "date" else "text")
        entry = AnswerEntry(label=q.text, answer=answer, aliases=[key], kind=kind)
        session.add(entry)
    session.flush()
    return entry


def get_owner_name(session: Session) -> str:
    """The owner's full name from the answer bank (First name + Last name); "" when either is blank."""
    rows = dict(session.execute(
        select(AnswerEntry.label, AnswerEntry.answer).where(AnswerEntry.label.in_(("First name", "Last name")))).all())
    first, last = (rows.get("First name") or "").strip(), (rows.get("Last name") or "").strip()
    return f"{first} {last}" if first and last else ""

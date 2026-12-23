"""Bank entries that ask the same question in different words, and a saved answer for a new question.

By wording: the synonym-aware matcher (GenAI = Generative AI, CCTC = Current CTC). By meaning: the
local embedding model on this Mac (Ollama, 127.0.0.1); nothing leaves the Mac, and when Ollama isn't
running only the wording side is used. Meaning only ever SUGGESTS: "authorised to work in the US" and
"...in the country you're applying for" are close in meaning but need opposite answers, so the owner
confirms every merge and every "Same as" (the robot itself still fills only exact and alias matches)."""
from __future__ import annotations

import asyncio
import math
import re

import httpx
from rapidfuzz import fuzz

from .answers import AnswerBank, Question, Resolved, canon, content_tokens, value_for
from .local_llm import chat_json
from .models import AnswerEntry

EMBED_URL = "http://127.0.0.1:11434/api/embed"
EMBED_MODEL = "hf.co/ggml-org/embeddinggemma-300M-GGUF:latest"
PAIR_MIN = 0.86     # bank pairs by meaning (measured 2026-12-16: GEN AI~Generative AI 0.94, US~"the country" 0.84)
SUGGEST_MIN = 0.85  # "Same as" for a new question
WORDING_MIN = 80    # a near-miss by wording (the robot itself needs 90 and every content word)
AI_CHOICES = 8      # saved questions the local AI picks among, nearest in meaning first
_asking: set[asyncio.Task] = set()
AI_TIMEOUT_S = 10   # after this the question is simply asked
_cache: dict[str, list[float]] = {}


def company_specific(e: AnswerEntry) -> bool:
    """Consent and policy items saved per company ("HP — Application Questions — ..."): never merged."""
    return " — " in e.label


async def embed(texts: list[str], http: httpx.AsyncClient | None = None) -> dict[str, list[float]] | None:
    """Vectors for the texts (cached), or None when the local model isn't available."""
    missing = [t for t in dict.fromkeys(texts) if t not in _cache]
    if missing:
        try:
            body = {"model": EMBED_MODEL, "input": missing}
            if http is not None:
                resp = await http.post(EMBED_URL, json=body, timeout=60)
            else:
                async with httpx.AsyncClient() as client:
                    resp = await client.post(EMBED_URL, json=body, timeout=60)
            vectors = resp.json()["embeddings"] if resp.status_code == 200 else None
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            vectors = None
        if not vectors or len(vectors) != len(missing):
            return None
        _cache.update(zip(missing, vectors))
    return {t: _cache[t] for t in texts}


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a) * sum(y * y for y in b))
    return dot / norm if norm else 0.0


def _names(e: AnswerEntry) -> list[str]:
    return [e.label, *(e.aliases or [])]


def _answer_class(answer: str) -> str:
    a = (answer or "").strip().lower()
    if a in ("yes", "no", "y", "n", "true", "false"):
        return "yes_no"
    return "number" if re.fullmatch(r"[\d.,\s+-]+(years?|days?|months?|lpa|lacs?|lakhs?)?", a) else "other"


# Question phrasing only; unlike the matcher's filler list this keeps words such as "state" (City vs State).
_PHRASING = frozenset("""
a an the is are am was were be been you your do does did have has had what which how many much please kindly
enter mention provide share specify tell in of to for on at as with by from and or if any can could will would
currently current required years year yrs experience
""".split())


def _subject(text: str) -> set[str]:
    return {t for t in canon(text).split() if t not in _PHRASING}


def _lacks(xs: set[str], ys: set[str]) -> bool:
    return any(all(x != y and fuzz.ratio(x, y) < 85 for y in ys) for x in xs)


def _different_subject(a: str, b: str) -> bool:
    """Same frame, different slot: each side has a word the other lacks ("current" vs "expected" CTC,
    "Sales" vs "Service" Cloud, "Gen AI" vs "AI", City vs State). Close in meaning, opposite in answer."""
    ta, tb = _subject(a), _subject(b)
    return _lacks(ta, tb) and _lacks(tb, ta)


def _same_answer(a: AnswerEntry, b: AnswerEntry) -> bool:
    return canon(a.answer or "") == canon(b.answer or "")


def meaning_pairable(a: AnswerEntry, b: AnswerEntry) -> bool:
    """A meaning-only pair worth showing: answers of one sort (no Yes/No beside a number), no swapped subject,
    and an extra word on one side ("Generative AI in Banking", "Service Cloud") only when the answers already
    agree, so merging those changes nothing."""
    classes = {_answer_class(a.answer), _answer_class(b.answer)}
    if "yes_no" in classes and len(classes) > 1:
        return False
    if _different_subject(a.label, b.label):
        return False
    ta, tb = _subject(a.label), _subject(b.label)
    return _same_answer(a, b) or not (_lacks(ta, tb) or _lacks(tb, ta))


def same_by_wording(a: AnswerEntry, b: AnswerEntry) -> bool:
    """One entry's question is answered by the other under the robot's own (synonym-aware) rules."""
    return any(AnswerBank([b]).match(Question(n), include_blank=True) is not None for n in _names(a)) or \
        any(AnswerBank([a]).match(Question(n), include_blank=True) is not None for n in _names(b))


async def similar_pairs(entries: list[AnswerEntry], dismissed: set[tuple[int, int]],
                        http: httpx.AsyncClient | None = None) -> list[dict]:
    """Pairs worth merging, most certain first: {"a", "b", "how": "wording" | "meaning", "score"}."""
    pool = [e for e in entries if not company_specific(e)]
    vectors = await embed([e.label for e in pool], http)
    out = []
    for i, a in enumerate(pool):
        for b in pool[i + 1:]:
            key = (min(a.id, b.id), max(a.id, b.id))
            if key in dismissed:
                continue
            if same_by_wording(a, b):
                out.append({"a": a, "b": b, "how": "wording", "score": 1.0})
            elif vectors is not None and (score := cosine(vectors[a.label], vectors[b.label])) >= PAIR_MIN \
                    and meaning_pairable(a, b):
                out.append({"a": a, "b": b, "how": "meaning", "score": round(score, 2)})
    return sorted(out, key=lambda p: (p["how"] != "wording", -p["score"]))


async def suggest(entries: list[AnswerEntry], q: Question,
                  http: httpx.AsyncClient | None = None) -> tuple[AnswerEntry, Resolved, str] | None:
    """The saved answer most likely meant by a new question, if it fits the question's options: by wording, by
    meaning, else the local AI's pick."""
    # Hidden (sensitive) answers are never offered: "Use it" would show them on screen.
    pool = [e for e in entries if e.answer.strip() and not e.sensitive and not company_specific(e)]
    text = canon(q.text)
    best: tuple[float, AnswerEntry, str] | None = None
    vectors = None
    for e in pool:  # a near-miss by wording first: cheap, and the clearest to the owner
        score = max(fuzz.token_sort_ratio(text, canon(n)) for n in _names(e))
        if score >= WORDING_MIN and content_tokens(q.text) & content_tokens(e.label) and (best is None or score > best[0]):
            best = (score / 100, e, "wording")
    if best is None:
        vectors = await embed([q.text, *(e.label for e in pool)], http)
        if vectors is not None:
            for e in pool:
                score = cosine(vectors[q.text], vectors[e.label])
                if score >= SUGGEST_MIN and not _different_subject(q.text, e.label) and (best is None or score > best[0]):
                    best = (score, e, "meaning")
    if best is None and vectors is not None:
        near = sorted(pool, key=lambda e: -cosine(vectors[q.text], vectors[e.label]))[:AI_CHOICES]
        if (e := await _ai_pick(q, near, http)) is not None:
            best = (0.0, e, "ai")
    if best is None:
        return None
    resolved = value_for(best[1], q)
    return (best[1], resolved, best[2]) if resolved is not None else None


PICK = """You match a job application question to a question the applicant already answered. Reply with JSON {"pick": number}.
Pick a saved question only if it asks for the same fact, so that its saved answer is a true and complete answer to the new
question. Reply {"pick": 0} when none does. Different company, country, city, skill, time span or unit (days/weeks,
monthly/yearly) means a different fact. A saved question about "this company" or "us" fits any company the new question asks
about."""
CHECK = """You check whether a saved answer can be reused. Reply with JSON {"same": true} or {"same": false}. same is true only if
both questions ask for the same fact, so the saved answer is always also true for the new question. A different company,
country, city, skill, time span or unit means false. "This company" or "us" fits any company named."""


async def _ai_pick(q: Question, near: list[AnswerEntry], http: httpx.AsyncClient | None) -> AnswerEntry | None:
    """The saved question the local AI finds the same, asked twice: alone, its first pick was wrong for 29 of 101
    past questions; with the second look, for 3 (2026-12-23). So it only ever suggests. None when the AI is off,
    missing, slow or answers something else: the question is then asked as usual."""
    async def ask() -> AnswerEntry | None:
        listed = "\n".join(f"{n}. {e.label[:300]} (answer: {e.answer[:80]})" for n, e in enumerate(near, 1))
        reply = await chat_json(PICK, f"New question: {q.text[:500]}\n\nSaved questions:\n{listed}", http=http)
        n = (reply or {}).get("pick")
        if type(n) is not int or not 1 <= n <= len(near):
            return None
        e = near[n - 1]
        reply = await chat_json(CHECK, f"New question: {q.text[:500]}\nSaved question: {e.label[:300]}\n"
                                       f"Saved answer: {e.answer[:80]}", http=http)
        return e if (reply or {}).get("same") is True else None

    if not near:
        return None
    task = asyncio.create_task(ask())
    _asking.add(task)  # kept until done: a first call that only loads the model is let finish, for the next question
    task.add_done_callback(_asking.discard)
    done, _ = await asyncio.wait({task}, timeout=AI_TIMEOUT_S)
    return task.result() if done and task.exception() is None else None


def merge(keep: AnswerEntry, drop: AnswerEntry) -> None:
    """`drop`'s wordings become aliases of `keep` (whose answer stays); the caller deletes `drop` and commits."""
    aliases = list(keep.aliases or [])
    seen = {canon(a) for a in aliases} | {canon(keep.label)}
    for name in _names(drop):
        if (c := canon(name)) and c not in seen:
            aliases.append(c)
            seen.add(c)
    keep.aliases = aliases
    keep.usage_count = (keep.usage_count or 0) + (drop.usage_count or 0)

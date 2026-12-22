"""Questions the owner has no saved answer for, in one list: those an application is waiting on, those that
stopped one, those a company's form asked while it was being filled, and the usual ones every form asks."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .answers import AnswerBank, Question, canon, record_answer
from .models import AnswerEntry, Application, WantedAnswer

LOOK_BACK = timedelta(days=30)
MAX_ITEMS = 40
MAX_OPTIONS = 60
MAX_LABEL = 300
# Asked by most company forms; shown only while the bank cannot answer them.
COMMON: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("First name", "text", ()), ("Last name", "text", ()), ("Phone number", "text", ()),
    ("Current location", "text", ()), ("Notice period", "text", ()), ("Current CTC", "number", ()),
    ("Expected CTC", "number", ()), ("Total experience (years)", "number", ()), ("LinkedIn URL", "text", ()),
    ("School", "text", ()), ("Degree", "text", ()), ("Field of study", "text", ()),
    ("Graduation year", "number", ()), ("Current company", "text", ()), ("Current job title", "text", ()),
    ("Preferred first name", "text", ()), ("Location preference", "text", ()),
    ("Authorised to work in India", "choice", ("Yes", "No")), ("Willing to relocate", "choice", ("Yes", "No")),
)
_NEEDS = re.compile(r"^.{1,80}? needs: (.+)$", re.S)
_REFUSED = re.compile(r"([^:;]+): \1 is required", re.I)
# Not something to save once and reuse: consent, secrets, codes.
_PRIVATE = re.compile(r"password|passcode|captcha|\botp\b|verification code|one.time code|i (?:agree|accept|consent|acknowledge)"
                      r"|privacy (?:policy|notice)|terms (?:and|&|of)", re.I)


def askable(label: str) -> bool:
    label = label.strip()
    return bool(canon(label)) and "\u2026" not in label and len(label) <= MAX_LABEL and not _PRIVATE.search(label)


def _from_error(text: str) -> list[str]:
    m = _NEEDS.match(text or "")
    if m:
        # "A?, B" is two questions; a comma inside one ("Yes, I am") only makes a wording nobody answers.
        return [p.strip() for p in re.split(r"(?<=\?),\s*|,\s+(?=[A-Z])", m.group(1)) if p.strip()]
    if (text or "").startswith("Greenhouse refused the form"):
        return [x.strip() for x in _REFUSED.findall(text.split(":", 1)[1])]
    return []


def note(session: Session, q: Question, company: str, now: datetime) -> None:
    """A company's form asked something the bank cannot answer. The caller commits."""
    if not askable(q.text):
        return
    key = canon(q.text)
    row = session.scalar(select(WantedAnswer).where(WantedAnswer.key == key))
    if row is None:
        row = WantedAnswer(key=key, companies=[], dismissed=False)
        session.add(row)
    row.label, row.kind, row.options, row.last_at = q.text, q.kind, list(q.options)[:MAX_OPTIONS], now
    if company and company not in (row.companies or []):
        row.companies = [*(row.companies or []), company][-10:]
    session.flush()


def missing(session: Session, now: datetime) -> list[dict]:
    bank = AnswerBank(list(session.scalars(select(AnswerEntry))))
    rows = {r.key: r for r in session.scalars(select(WantedAnswer))}
    hidden = {k for k, r in rows.items() if r.dismissed}
    out: dict[str, dict] = {}

    def add(q: Question, company: str) -> None:
        key = canon(q.text)
        if not askable(q.text) or key in hidden or bank.resolve(q) is not None or bank.resolve(q, exact_only=True):
            return
        item = out.setdefault(key, {"label": q.text.strip(), "kind": q.kind, "options": list(q.options)[:MAX_OPTIONS],
                                    "companies": []})
        if q.options and not item["options"]:
            item["kind"], item["options"] = q.kind, list(q.options)[:MAX_OPTIONS]
        if company and company not in item["companies"]:
            item["companies"].append(company)

    for app in session.scalars(select(Application).where(
            Application.updated_at >= now - LOOK_BACK,
            Application.status.in_(("needs_answer", "failed", "skipped", "matched")))):
        for p in app.pending_questions or []:
            add(Question(str(p.get("text") or ""), p.get("kind") or "text", tuple(p.get("options") or ())), app.job.company)
        for label in _from_error(app.last_error):
            add(Question(label), app.job.company)
    for r in rows.values():
        add(Question(r.label, r.kind, tuple(r.options or ())), ", ".join(r.companies or []))
    for label, kind, options in COMMON:
        add(Question(label, kind, options), "")
    return sorted(out.values(), key=lambda i: -len(i["companies"]))[:MAX_ITEMS]


def save(session: Session, q: Question, answer: str) -> None:
    record_answer(session, q, answer)
    row = session.scalar(select(WantedAnswer).where(WantedAnswer.key == canon(q.text)))
    if row is not None:
        session.delete(row)
    session.commit()


def dismiss(session: Session, label: str, now: datetime) -> None:
    key = canon(label)
    row = session.scalar(select(WantedAnswer).where(WantedAnswer.key == key))
    if row is None:
        row = WantedAnswer(key=key, label=label, companies=[], options=[], last_at=now)
        session.add(row)
    row.dismissed = True
    session.commit()

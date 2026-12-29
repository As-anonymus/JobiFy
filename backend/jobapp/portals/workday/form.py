"""Workday step engine: read one apply-flow step, fill it from the owner's answer bank.

`read_step` reads the fields of the step on screen (docs/workday-apply-notes.md §4). `fill_step`
decides every field first and collects every unknown; when anything is unknown or unsupported it
fills nothing. It never clicks Next / Save and Continue / Submit (one `pageFooterNextButton`): the
caller decides.

What gets filled (the brief, amended by the owner's rulings):
- Required fields whose value is empty, from the bank. Autofill values are kept, except:
- R15 (a) First / Last name are always set from the bank when it has them (autofill used ALL CAPS).
- R15 (b) / R18 Address line 1 / 2, City, State, Postal code are set from the bank when it has them;
  otherwise only an optional address LINE autofill filled is cleared (it put the resume heading there);
  autofilled City / State / Postal code / Country are kept.
- R15 (c) Phone number is typed as national digits only; Country Phone Code is chosen in its own
  widget, Phone Device Type from the bank.
- R15 (d) Optional fields are filled only when the bank has an answer AND the field is LinkedIn,
  Degree, Field of study or How did you hear about us. Every other optional field is left alone.
- R15 (e) Hidden inputs and the `beecatcher` honeypot are never touched. A file field is touched only
  when it is a required, empty Resume/CV field (round 9: a draft resumed past Autofill): it gets the
  configured resume, one file, and counts as a write. Any other required, empty file field makes the
  step unsupported (the owner uploads no cover letters).
- R17 Consent / terms / acknowledgement / privacy items are answered only from a bank entry whose
  label or alias IS the item's full question: "<company> — <step> — <step intro> — <section> — <label>",
  so each company's wording (and what it refers to) is asked once.
- Round 11 (owner decision): Work Experience's "I currently work here" checkbox is a profile question,
  not consent. Only the first entry's box is ticked, when the bank says Yes; its To is then never filled
  (ticking removes it; the outcome asks for a reread), and asked if it is still required after the tick.
- My Experience (owner decision 2026-12-23): when the owner saved their work and education (history.py), each entry
  is matched to one saved item (experience.py) and every differing field is corrected, filled or not, optional or
  not. An entry that could be several saved items is asked. Without saved items the rules above apply.
- A required field read_step cannot use (kind "unsupported"), or several repeating entries taking one
  saved answer, make the step `unsupported` before anything is written.
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import re
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Literal, NamedTuple, Protocol, runtime_checkable

from playwright.async_api import Error as PlaywrightError
from rapidfuzz import fuzz

from jobapp.answers import AnswerBank, Question, Resolved, map_option, norm
from jobapp.models import AnswerEntry
from jobapp.portals.naukri.chatbot import ACTION_TIMEOUT_MS, POLL_SECONDS, TYPE_DELAY_MS, Delay
from jobapp import topics
from jobapp.portals.workday import experience, selectors as S

# "unsupported": a field read_step cannot use (e.g. a radio group); fill_step refuses it when required.
Kind = Literal["text", "number", "choice", "multi", "checkbox", "date", "file", "unsupported"]

LISTBOX_TIMEOUT_S = 5.0  # options appear after the click (§4)
MAX_SKILLS = 10  # searched one by one, each a server request
PROMPT_TIMEOUT_S = 8.0  # server search results (§4, #217 → #218)
LATE_CONTENT_TIMEOUT_S = 15.0  # Education skeleton, empty questions container (§6, §7)
CLOSE_TIMEOUT_S = 2.0
READ_PAUSE_SECONDS = (0.3, 0.8)  # read_step: between opening dropdowns
CONSENT_TEXT_MAX = 1500
log = logging.getLogger(__name__)
YES_NO = ("Yes", "No")
PASTE_OVER = 300  # characters


@dataclass(frozen=True)
class FieldView:
    automation_id: str  # the wrapper's data-fkit-id (unique within the render), else its formField key
    label: str
    kind: Kind
    options: tuple[str, ...]  # dropdown options; () for searchable prompts (only a search lists them)
    required: bool
    value: str  # "" when empty; checkbox "true" when ticked; prompt: selected pills joined by ", "
    section: str = ""  # the section heading (h4) the field sits under, "" when none
    rejected: bool = False  # Save and Continue refused its value: written again, never kept


@dataclass(frozen=True)
class StepView:
    title: str
    fields: tuple[FieldView, ...]
    is_review: bool
    intro: str = ""  # all instructional text of the step, whitespace-collapsed
    company: str = ""  # who the step belongs to (passed in by the caller)


class FillOutcome(NamedTuple):
    filled: tuple[int, ...]  # answer-bank entry ids used
    unknown: tuple[Question, ...]  # for the owner; nothing was filled when this is non-empty
    unsupported: str | None  # why the step cannot be filled; nothing was filled (or the fill broke off)
    reread: bool = False  # round 11: a tick changed the step (To went away): read it again before Next


class FillError(Exception):
    """A DOM action did not take effect; the message is the reason for the caller."""


class AutoChosen(FillError):
    """A prompt chose a value by itself on a search (round 5, Haleon: its single hit on Enter). `label` is
    the new pill. The caller accepts it when it is the intended value, else removes it (remove_pill)."""

    def __init__(self, field_label: str, label: str):
        super().__init__(f"'{field_label}' chose '{label}' by itself")
        self.label = label


# --- Which bank question a field is ---

# Standard field keys (§5, §6) → the seeded bank entry's label, so answers land in the seeds.
BANK_QUESTION = {
    "legalName--firstName": "First name",
    "legalName--lastName": "Last name",
    "phoneNumber": "Phone number",
    "phoneType": "Phone device type",
    "countryPhoneCode": "Country phone code",
    "addressLine1": "Address line 1",
    "addressLine2": "Address line 2",
    "city": "City",
    "postalCode": "Postal code",
    "country": "Country",
    "source": "How did you hear about us",
    "degree": "Degree",
    "fieldOfStudy": "Field of study",
    "linkedInAccount": "LinkedIn URL",
    "skills": "Skills (separate with commas)",
}
NAME_KEYS = frozenset({"legalName--firstName", "legalName--lastName"})
PHONE_KEY = "phoneNumber"
COUNTRY_CODE_KEY = "countryPhoneCode"
DEVICE_TYPE_KEY = "phoneType"
ADDRESS_SECTION = "address"
ADDRESS_KEYS = frozenset({"addressLine1", "addressLine2", "city", "postalCode"})  # §5; no State on the India form
ADDRESS_CLEAR_KEYS = frozenset({"addressLine1", "addressLine2"})  # R18: where autofill put the resume heading
STATE_LABELS = frozenset({"state", "state province", "province"})
OPTIONAL_FILL_KEYS = frozenset({"linkedInAccount", "degree", "fieldOfStudy", "source"})  # R15 (d)
# R15 (a) by label too: Haleon's name fields may not use the legalName keys (round 3, no DOM yet).
NAME_LABEL_QUESTION = {"given name s": "First name", "given names": "First name", "given name": "First name",
                       "first name": "First name", "family name": "Last name", "last name": "Last name",
                       "surname": "Last name"}
LIST_SCROLLS = 40   # screens of a long option list read at most
LIST_DRAW_S = 0.25  # a scrolled list draws its new rows
SOURCE_KEY = "source"
SOURCE_LABEL = "how did you hear about us"
# Owner decision B (round 3): "How did you hear about us?" takes the first option of the first group
# that has one; each group lists the prompt searches to try and the patterns an option must match.
SOURCE_GROUPS = (
    (("Career Site", "Careers", "Company Website"),
     re.compile(r"\bcompany career site\b|\bcareers? (?:site|page|website)\b|\bcompany web ?site\b", re.I)),
    (("Advert",), re.compile(r"\badverti[sz]ement\b|\bjob advert\b|\badvert\b", re.I)),
    (("Job Board", "Job Portal", "Job Site", "Naukri", "LinkedIn"),
     re.compile(r"\bjob (?:portal|board|site)s?\b|\bnaukri\b|\blinkedin\b", re.I)),
)
# Owner decision A (round 3): "Have you (ever) worked for/at <company> …?" is answered from this seed.
PREVIOUS_WORK_QUESTION = "Previously worked for this company"
_PREVIOUS_WORK = re.compile(
    r"^(?:have|did) you (?:ever )?(?:previously |formerly )?(?:been )?(?:work(?:ed)?|employed) (?:for|at|by|with) "
    r"this company\b(?P<rest>.*)$", re.I)
_PREVIOUS_WORK_NOT = re.compile(
    r"\b(relatives?|family|friends?|spouse|currently|now|terminat\w*|dismiss\w*|fired|disciplin\w*|reason|why|when"
    r"|which|what|where|how|another|other)\b", re.I)
_COMPANY_SUFFIX = re.compile(
    r"\s+(group|inc|ltd|limited|plc|llc|corp|corporation|holdings?|technologies|pvt|private|india|co)\.?$", re.I)
# R17: consent-like items are answered only from an exact saved answer for the same company and text.
_CONSENT_WORDS = re.compile(
    r"\b(agree\w*|consent\w*|acknowledg\w*|privacy|certify|declar\w*|attest\w*|confirm\w*|understand\w*"
    r"|disclosures?|polic(y|ies)|signature|gender)\b", re.I)
_TERMS = re.compile(r"(?<![-\w])(terms|conditions)\b", re.I)  # T&C; not "long-term"
_AUTHORISE = re.compile(r"\bauthori[sz]\w*", re.I)
_AUTHORISE_CONTEXT = re.compile(r"\b(process\w*|background|checks?|consent\w*)\b", re.I)
_ACCEPT = re.compile(r"\baccept\w*", re.I)
_ACCEPT_CONTEXT = re.compile(r"\b(terms|conditions|polic(y|ies)|privacy)\b", re.I)


def field_key(f: FieldView) -> str:
    return f.automation_id.split("--", 1)[1] if "--" in f.automation_id else f.automation_id


def _section(f: FieldView) -> str:
    return re.sub(r"-\d+$", "", f.automation_id.split("--", 1)[0]) if "--" in f.automation_id else ""


def is_consent(f: FieldView) -> bool:
    """A consent / terms / acknowledgement / declaration / disclosure item (R17): every checkbox, and
    wording with those keywords. "Authorise" counts only about processing or a background check
    ("authorised to work" is a normal question); "accept" only about terms or a policy."""
    if is_current_job_box(f):  # round 11: a profile question
        return False
    t = f.label
    return (f.kind == "checkbox" or bool(_CONSENT_WORDS.search(t)) or bool(_TERMS.search(t))
            or bool(_AUTHORISE.search(t) and _AUTHORISE_CONTEXT.search(t))
            or bool(_ACCEPT.search(t) and _ACCEPT_CONTEXT.search(t)))


CURRENT_JOB_LABEL = "i currently work here"
END_DATE_KEY = "endDate"


def is_current_job_box(f: FieldView) -> bool:
    """Work Experience's "I currently work here" checkbox (round 11, fixture 20)."""
    return f.kind == "checkbox" and _instance(f) == "workExperience" and norm(f.label) == CURRENT_JOB_LABEL


def _entry_index(f: FieldView) -> int:
    return int(f.automation_id.split("--", 1)[0].rsplit("-", 1)[1])


def _current_job(step: StepView, bank: AnswerBank, company: str):
    """Owner decision 2026-12-08: the owner has one current job, Work Experience 1 (the entry with the
    lowest index). (its box, the bank's Yes) when the bank says Yes to "Work Experience — I currently
    work here" for it, else None."""
    boxes = [f for f in step.fields if is_current_job_box(f)]
    if not boxes:
        return None
    box = min(boxes, key=_entry_index)
    r = _resolve(bank, Question(question_text(box, step, company), "choice", YES_NO), False)
    return (box, r) if r is not None and r.value == "Yes" else None


def consent_text(f: FieldView, step: StepView | None, company: str = "") -> str:
    """The question for a consent item: company — step — step intro — section — label, so the owner
    sees what is agreed to and each company's wording is asked once. Bounded, keeping start and label."""
    title, intro = (step.title, step.intro) if step is not None else ("", "")
    head = " — ".join(p for p in (company, title, intro, f.section) if p)
    if not head:
        return f.label
    text = f"{head} — {f.label}"
    if len(text) > CONSENT_TEXT_MAX:
        room = max(CONSENT_TEXT_MAX - len(f.label) - len("… — "), 0)
        text = f"{head[:room].rstrip()}… — {f.label}"[-CONSENT_TEXT_MAX:]
    return text


def question_text(f: FieldView, step: StepView | None = None, company: str = "") -> str:
    if is_consent(f):
        return consent_text(f, step, company or (step.company if step is not None else ""))
    return BANK_QUESTION.get(field_key(f)) or (NAME_LABEL_QUESTION.get(norm(f.label)) if f.kind == "text" else None) \
        or _qualified(f)


# Round 7: fields of a repeating section ("workExperience-4--startDate", "education-1--...") are asked
# as "<Section> — <Label>", so a generic "From" never fills both Work Experience and Education.
_REPEATING = re.compile(r"^([A-Za-z]+)-\d+$")
SECTION_NAMES = {"workExperience": "Work Experience", "education": "Education", "language": "Languages",
                 "languages": "Languages", "certification": "Certifications", "certifications": "Certifications",
                 "websites": "Websites", "website": "Websites"}


def section_name(f: FieldView) -> str:
    """The repeating section a field belongs to ("Work Experience"), or "" when it is not in one."""
    if "--" not in f.automation_id:
        return ""
    m = _REPEATING.match(f.automation_id.split("--", 1)[0])
    if m is None:
        return ""
    base = m.group(1)
    return SECTION_NAMES.get(base) or re.sub(r"\s*\d+$", "", f.section).strip() \
        or re.sub(r"(?<!^)(?=[A-Z])", " ", base).title()


def _qualified(f: FieldView) -> str:
    name = section_name(f)
    return f"{name} \u2014 {f.label}" if name else f.label


DATE_GRANULARITIES = ("date", "month", "year")
_MONTHS = {m: i for i, names in enumerate(
    (("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"), ("may",), ("jun", "june"),
     ("jul", "july"), ("aug", "august"), ("sep", "sept", "september"), ("oct", "october"), ("nov", "november"),
     ("dec", "december")), start=1) for m in names}


def date_granularity(f: FieldView) -> str:
    return f.options[0] if f.options and f.options[0] in DATE_GRANULARITIES else "date"


def parse_date_answer(raw: str, granularity: str = "date") -> tuple[int, int, int] | None:
    """(day, month, year) for a widget of `granularity` ("date", "month" or "year") from a saved answer
    in a common format: YYYY-MM-DD, DD/MM/YYYY, "7 July 2023", "7 Jul 2023", and for month or year
    widgets also MM/YYYY, YYYY-MM, "July 2023", and YYYY for a year. A part the widget does not show is 1.
    None when the answer is not one of these, is invalid, or is less precise than the widget (asked,
    never guessed)."""
    s = " ".join((raw or "").strip().replace(",", " ").split())
    d = mo = None
    if m := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s):
        y, mo, d = (int(x) for x in m.groups())
    elif m := re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s):
        d, mo, y = (int(x) for x in m.groups())
    elif m := re.fullmatch(r"(\d{1,2}) ([A-Za-z]+)\.? (\d{4})", s):
        d, mo, y = int(m.group(1)), _MONTHS.get(m.group(2).lower()), int(m.group(3))
    elif m := re.fullmatch(r"(\d{1,2})/(\d{4})", s):
        mo, y = int(m.group(1)), int(m.group(2))
    elif m := re.fullmatch(r"(\d{4})-(\d{1,2})", s):
        y, mo = int(m.group(1)), int(m.group(2))
    elif m := re.fullmatch(r"([A-Za-z]+)\.? (\d{4})", s):
        mo, y = _MONTHS.get(m.group(1).lower()), int(m.group(2))
    elif m := re.fullmatch(r"(\d{4})", s):
        y = int(m.group(1))
    else:
        return None
    if (granularity == "date" and d is None) or (granularity == "month" and mo is None):
        return None
    if (mo is None and s != str(y)) or (mo is not None and not 1 <= mo <= 12):
        return None
    try:
        date(y, mo or 1, d or 1)
    except ValueError:
        return None
    return d or 1, mo or 1, y


def _is_name(f: FieldView) -> bool:
    return f.kind == "text" and (field_key(f) in NAME_KEYS or norm(f.label) in NAME_LABEL_QUESTION)


def _is_source(f: FieldView) -> bool:
    return field_key(f) == SOURCE_KEY or norm(f.label) == SOURCE_LABEL


def pick_source(options) -> str | None:
    """Owner decision B: the first option of the first group (career site, advert, job board) that has one."""
    for _, pattern in SOURCE_GROUPS:
        for o in options:
            if pattern.search(o):
                return o
    return None


_OTHER = re.compile(r"^others?\b", re.I)
_COMMON_SOURCES = tuple(re.compile(p, re.I) for p in (
    r"^indeed\b", r"^glassdoor\b", r"^google\b", r"^(?:internet|online|web) ?(?:search)?$", r"^social (?:media|network\w*)\b"))


def source_leaf(options) -> str | None:
    """B1: the choice inside a "How did you hear about us?" group: owner decision B, else "Other", else a common
    site (owner, 2026-12-24). Never one that claims a person, an event or an agency."""
    return (pick_source(options) or next((o for o in options if _OTHER.search(o.strip())), None)
            or next((o for p in _COMMON_SOURCES for o in options if p.search(o)), None))


def company_names(company: str, tenant: str = "") -> list[str]:
    names = {company.strip(), _COMPANY_SUFFIX.sub("", company.strip()), tenant.strip()}
    return sorted((n for n in names if len(n) >= 3), key=len, reverse=True)


def previous_work_question(f: FieldView, company: str, tenant: str = "") -> str | None:
    """Owner decision A: PREVIOUS_WORK_QUESTION when the field asks whether the owner worked for this
    company before (the company or tenant name replaced by "this company"), else None."""
    if f.kind != "choice":
        return None
    text = " ".join(f.label.split())
    for name in company_names(company, tenant):
        text = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", "this company", text, flags=re.I)
    m = _PREVIOUS_WORK.match(text)
    if m is None or _PREVIOUS_WORK_NOT.search(m.group("rest")):
        return None
    return PREVIOUS_WORK_QUESTION


def _is_address(f: FieldView) -> bool:
    return _section(f) == ADDRESS_SECTION and (field_key(f) in ADDRESS_KEYS or norm(f.label) in STATE_LABELS)


def _instance(f: FieldView) -> str | None:
    """The section of a repeating entry ("education" for education-191--degree), else None."""
    m = re.fullmatch(r"(.+)-\d+", f.automation_id.split("--", 1)[0]) if "--" in f.automation_id else None
    return m.group(1) if m else None


def _section_name(section: str) -> str:
    words = re.sub(r"(?<!^)(?=[A-Z])", " ", section)
    return words[:1].upper() + words[1:]


def _ask(f: FieldView, text: str) -> Question:
    if f.kind == "date":  # round 7: the phone shows a picker of the widget's granularity
        return Question(text, "date", (date_granularity(f),))
    if f.kind == "checkbox":
        return Question(text, "choice", YES_NO)
    if f.kind in ("choice", "multi"):
        return Question(text, f.kind, f.options) if f.options else Question(text, "text")
    return Question(text, f.kind if f.kind == "number" else "text")


def require_fields(step: StepView, names) -> tuple[StepView, int]:
    """The step with the fields Workday's Save and Continue called required (by label) marked required, and how
    many were found and can still be filled: one that looked optional, or a question that only appeared after
    another was answered (live Walmart: already marked required, still empty). It is then filled from the bank
    or asked, like any required field (B2)."""
    wanted = {norm(n) for n in names}
    found = 0
    fields = []
    for f in step.fields:
        if norm(f.label) in wanted and (not f.required or not f.value.strip()):
            f, found = replace(f, required=True), found + 1
        fields.append(f)
    return replace(step, fields=tuple(fields)), found


def reject_fields(step: StepView, labels, ids=()) -> tuple[StepView, tuple[FieldView, ...]]:
    """The step with the fields whose value Save and Continue refused marked so, and those fields. Labels repeat
    ("From" in every job): the ones the page itself marks invalid (`ids`) decide when there are any."""
    wanted = {norm(x) for x in labels}
    hits = [f for f in step.fields if norm(f.label) in wanted and f.kind not in ("file", "multi", "unsupported")]
    marked = [f for f in hits if f.automation_id in ids]
    hit = {f.automation_id for f in marked or hits}
    fields = tuple(replace(f, rejected=True) if f.automation_id in hit else f for f in step.fields)
    return replace(step, fields=fields), tuple(f for f in fields if f.rejected)


def ask_fields(step: StepView, fields, bank: AnswerBank, company: str = "") -> tuple[Question, ...]:
    """Questions for refused fields, worded so the answer reaches the same field on the next try."""
    wanted = experience.match(step, bank).wanted
    out = {}
    for f in fields:
        q = _ask(f, wanted[f.automation_id].question if f.automation_id in wanted else question_text(f, step, company))
        out.setdefault(norm(q.text), q)
    return tuple(out.values())


def _saved(bank: AnswerBank, text: str, exact: bool) -> AnswerEntry | None:
    """The bank entry with a non-blank answer for this question (raw answer wanted), if any."""
    q = Question(text)
    hit = bank.match_exact(q, include_blank=True) if exact else bank.match(q, include_blank=True)
    return hit if hit is not None and (hit.answer or "").strip() else None


def _resolve(bank: AnswerBank, q: Question, exact: bool) -> Resolved | None:
    r = bank.resolve(q, exact_only=exact)
    if r is None and q.kind == "text":  # e.g. a choice-kind seed ("State") answering a text input
        e = _saved(bank, q.text, exact)
        return Resolved(e.id, e.answer.strip()) if e else None
    if r is None and not exact and (r := topics.resolve(bank, q)) is not None:
        log.info("answered from a confirmed topic: %s -> %s", q.text[:120], r.value)
    return r


# --- Phone numbers and dates ---

NATIONAL_LENGTH = {"91": 10}  # India: 10-digit national numbers
TRUNK_ZERO_CODES = frozenset({"91"})  # India writes a trunk 0 before the national number


def national_number(raw: str, country_codes) -> str | None:
    """National digits of a phone number (R15 c), without spaces, dashes, dots and parentheses.
    - A country code is dropped when written with "+" (or the "00" international prefix): it must be
      a known code, else None. Without "+", only when the digits start with a known code AND the rest
      has that country's national length (India: 10).
    - A leading trunk 0 is dropped only for India.
    None when it cannot be done safely."""
    s = (raw or "").strip()
    if not s:
        return ""
    if re.search(r"[^\d\s+\-().]", s):
        return None
    digits = re.sub(r"\D", "", s)
    codes = sorted({c for c in country_codes if c}, key=len, reverse=True)
    intl = re.match(r"^\(?\s*(\+|00)", s)
    if intl:
        if intl.group(1) == "00":
            digits = digits[2:]
        code = next((c for c in codes if digits.startswith(c)), None)
        if code is None:
            return None
        digits = digits[len(code):]
    else:
        for c in codes:
            if c in NATIONAL_LENGTH and digits.startswith(c) and len(digits) - len(c) == NATIONAL_LENGTH[c]:
                digits = digits[len(c):]
                break
    if digits.startswith("0") and TRUNK_ZERO_CODES & set(codes):
        digits = digits[1:]
    return digits or None


def _code_digits(s: str) -> str:
    m = re.search(r"\+\s*(\d+)", s or "")
    return m.group(1) if m else "".join(re.findall(r"\d", s or ""))


def _same_code(answer: str, value: str) -> bool:
    a, v = _code_digits(answer), _code_digits(value)
    if a:
        return a == v
    return bool(norm(answer)) and f" {norm(answer)} " in f" {norm(value)} "


def _pick_code(answer: str, options: tuple[str, ...]) -> str | None:
    """A bare code ("+91") picks the one option carrying it ("India (+91)"); ambiguous codes do not."""
    a = _code_digits(answer)
    hits = [o for o in options if a and _code_digits(o) == a]
    return hits[0] if len(hits) == 1 else None


def parse_date(raw: str) -> tuple[int, int, int] | None:
    """(day, month, year) from DD/MM/YYYY or YYYY-MM-DD; None for anything else or an invalid date."""
    s = (raw or "").strip()
    if m := re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s):
        d, mo, y = (int(x) for x in m.groups())
    elif m := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s):
        y, mo, d = (int(x) for x in m.groups())
    else:
        return None
    try:
        date(y, mo, d)
    except ValueError:
        return None
    return d, mo, y


# --- Deciding (pure) ---

@dataclass(frozen=True)
class _Action:
    field: FieldView
    op: Literal["type", "clear", "choose", "prompt", "check", "date", "source", "attach", "skills", "uncheck"]
    value: str = ""  # text to type, option to choose, or the prompt's search text
    entry_id: int | None = None
    label: str = ""  # prompt: the option to pick, known after the search
    day_month_year: tuple[int, int, int] | None = None
    question: str = ""  # My Experience: what to ask when the saved value is not on a prompt's list
    old: str = ""  # a prompt's wrong value: it hides the search box, so it is removed before the search
    keep: bool = False  # `old` says nearly the same: good enough when the list lacks the saved value


class _Unknown(NamedTuple):
    question: Question


class _Unsupported(NamedTuple):
    reason: str


_Decision = _Action | _Unknown | _Unsupported | None


def _fill_empty(f: FieldView, text: str, bank: AnswerBank, exact: bool) -> _Decision:
    """How to fill an empty field from the bank; unknown when the bank cannot answer it."""
    if f.kind in ("text", "number"):
        r = _resolve(bank, Question(text, f.kind), exact)
        return _Action(f, "type", str(r.value), r.entry_id) if r else _Unknown(_ask(f, text))
    if f.kind == "choice":
        if not f.options:  # searchable prompt: only a search lists options (§4)
            e = _saved(bank, text, exact)
            return _Action(f, "prompt", e.answer.strip(), e.id) if e else _Unknown(_ask(f, text))
        r = _resolve(bank, Question(text, "choice", f.options), exact)
        return _Action(f, "choose", str(r.value), r.entry_id) if r else _Unknown(_ask(f, text))
    if f.kind == "checkbox":
        r = _resolve(bank, Question(text, "choice", YES_NO), True)
        if r is None:
            return _Unknown(_ask(f, text))
        if r.value == "Yes":
            return _Action(f, "check", entry_id=r.entry_id)
        return _Unsupported(f"'{f.label}' is required but the saved answer is '{r.value}'")
    if f.kind == "date":
        e = _saved(bank, text, exact)
        if e is None:
            return _Unknown(_ask(f, text))
        dmy = parse_date_answer(e.answer, date_granularity(f))
        if dmy is None:  # round 7: not a date this widget can take: ask, with a date picker
            return _Unknown(_ask(f, text))
        return _Action(f, "date", entry_id=e.id, day_month_year=dmy)
    if f.kind == "multi" and field_key(f) in S.MULTI_PROMPT_KEYS:
        e = _saved(bank, text, exact) or _saved(bank, "Skills", True)
        return _Action(f, "skills", e.answer.strip(), e.id) if e else _Unknown(Question(text, "text"))
    if f.kind == "multi":
        return _Unsupported(f"'{f.label}' is a required multi-select (not supported)")
    return _Unsupported(f"'{f.label}' has an unsupported input")


def _decide(f: FieldView, text: str, bank: AnswerBank, codes: set[str]) -> _Decision:
    key = field_key(f)
    if f.kind == "file" or S.HONEYPOT_ID in f.automation_id.lower():
        return None  # R15 (e)
    if f.kind == "unsupported":
        return _Unsupported(f"'{f.label}' is a required field of an unsupported type") if f.required else None
    exact = is_consent(f)
    empty = not f.value.strip()
    need = _Unknown(_ask(f, text)) if f.required and empty else None

    if _is_name(f):  # R15 (a), by key or label
        e = _saved(bank, text, exact)
        if e is None:
            return need
        return None if f.value == e.answer.strip() else _Action(f, "type", e.answer.strip(), e.id)

    if _is_source(f) and f.kind == "choice" and empty:  # owner decision B
        if not f.options:
            return _Action(f, "source", text)  # a prompt: the searches happen in fill_step
        if (pick := pick_source(f.options)) is not None:
            return _Action(f, "choose", pick)

    if key == PHONE_KEY and f.kind in ("text", "number"):  # R15 (c)
        e = _saved(bank, text, exact)
        if e is None and empty:
            return need
        national = national_number(e.answer if e else f.value, codes)
        if national is None:
            if e is not None:
                return _Unsupported(f"'{f.label}': cannot reduce the saved '{e.answer.strip()}' to national digits")
            return _Unknown(_ask(f, text))  # autofill put something unreadable there: ask for the number
        if national == f.value:
            return None
        return _Action(f, "type", national, e.id if e else None)

    if key == COUNTRY_CODE_KEY and f.kind == "choice" and not f.options:  # R15 (c), prompt widget
        e = _saved(bank, text, exact)
        if empty:
            return _Action(f, "prompt", e.answer.strip(), e.id) if e else need
        if e is not None and not _same_code(e.answer, f.value):
            return _Unsupported(f"'{f.label}' is '{f.value}' but the answer bank says '{e.answer.strip()}'")
        return None

    if key == DEVICE_TYPE_KEY and f.kind == "choice" and f.options:  # R15 (c)
        r = _resolve(bank, Question(text, "choice", f.options), exact)
        if r is not None:
            return None if r.value == f.value else _Action(f, "choose", str(r.value), r.entry_id)

    if _is_address(f):  # R15 (b)
        if f.kind == "text":
            e = _saved(bank, text, exact)
            if e is not None:
                return None if f.value == e.answer.strip() else _Action(f, "type", e.answer.strip(), e.id)
            if key in ADDRESS_CLEAR_KEYS and not f.required and not empty:  # R18: keep City/State/Postal
                return _Action(f, "clear")
            return need
        if f.kind == "choice" and f.options:
            r = _resolve(bank, Question(text, "choice", f.options), exact)
            if r is not None:
                return None if r.value == f.value else _Action(f, "choose", str(r.value), r.entry_id)
            return need

    if not f.required:  # R15 (d): never asked, never fails the step
        if key in OPTIONAL_FILL_KEYS and empty:
            d = _fill_empty(f, text, bank, exact)
            return d if isinstance(d, _Action) else None
        return None
    if not empty:
        return None  # autofill (or the owner) already filled it
    return _fill_empty(f, text, bank, exact)


# A degree's level, for lists that name levels only ("Bachelors") while the owner saved "B.Tech".
_DEGREE_LEVELS = (
    (re.compile(r"^(b ?tech|b ?e|b ?sc|b ?com|b ?c ?a|b ?b ?a|b ?a|b ?s|bachelor\w*)\b"), re.compile(r"\bbachelor", re.I)),
    (re.compile(r"^(m ?b ?a|master\w* of business)\b"), re.compile(r"\bmba\b|business administration", re.I)),
    (re.compile(r"^(m ?tech|m ?e|m ?sc|m ?s|m ?c ?a|m ?a|m ?com|master\w*)\b"), re.compile(r"\bmaster", re.I)),
    (re.compile(r"^(ph ?d|doctor\w*)\b"), re.compile(r"\bdoctor|\bph\.?d", re.I)),
)


def _saved_option(w: experience.Wanted, value: str, options: tuple[str, ...]) -> str | None:
    """The list's option for a saved value; for a degree also the only option of its level."""
    if (opt := map_option(value, options)) is not None:
        return opt
    if w.attr == "degree":
        for mine, theirs in _DEGREE_LEVELS:
            if mine.search(norm(value)):
                hits = [o for o in options if theirs.search(o)]
                return hits[0] if len(hits) == 1 else None
    return None


def _decide_saved(f: FieldView, w: experience.Wanted, bank: AnswerBank):
    """My Experience: how to make the field say what the owner saved. False: nothing saved for it, so the usual
    rules apply. An answer given when Workday refused the saved value wins over it."""
    said = bank.match_exact(Question(w.question))
    value = said.answer.strip() if said is not None else str(w.value).strip()
    if not value:
        return False
    entry_id = said.id if said is not None else None
    ask = _Unknown(_ask(f, w.question)) if f.required or f.rejected else None
    now = "" if f.rejected else f.value.strip()
    if f.kind in ("text", "number"):
        if w.attr in ("start", "end") and "-" in value:
            return False  # a month in a plain box: no known format
        if now and (experience.same_text(now, value)
                    or (w.attr == "description" and fuzz.token_set_ratio(norm(now), norm(value)) >= 90)):
            return None
        return _Action(f, "type", value, entry_id)
    if f.kind == "date":
        dmy = parse_date_answer(value, date_granularity(f))
        if dmy is None:
            return ask if not now else None  # saved less exactly than the widget needs
        shown = [int(p) for p in re.split(r"\D+", now) if p]
        size = {"date": 3, "month": 2, "year": 1}[date_granularity(f)]
        return None if shown == list(dmy)[-size:] else _Action(f, "date", entry_id=entry_id, day_month_year=dmy)
    if f.kind == "choice" and f.options:
        opt = _saved_option(w, value, f.options)
        if opt is None and w.attr == "degree" and len(bank.history.education) == 1:
            if (r := _resolve(bank, Question(BANK_QUESTION["degree"], "choice", f.options), False)) is not None:
                opt, entry_id = str(r.value), r.entry_id
        if opt is None:
            return ask
        return None if now == opt else _Action(f, "choose", opt, entry_id)
    if f.kind == "choice":
        mine = str(w.value).strip()  # right too: `said` may be another company's name for the same school
        if now and (experience.same_text(now, value) or experience.same_text(now, mine)
                    or fuzz.ratio(norm(now), norm(value)) >= experience.CLOSE):
            return None
        return _Action(f, "prompt", value, entry_id, question=w.question, old=f.value.strip(),
                       keep=experience.close(now, value) or experience.close(now, mine))
    return False


def _plan(step: StepView, bank: AnswerBank, company: str, tenant: str = ""):
    codes = {_code_digits(f.value) for f in step.fields if field_key(f) == COUNTRY_CODE_KEY and f.value}
    if e := _saved(bank, BANK_QUESTION[COUNTRY_CODE_KEY], False):
        codes.add(_code_digits(e.answer))
    actions, unknown, unsupported = [], [], []
    mine = experience.match(step, bank)
    unknown += mine.asks
    current = None if mine.wanted else _current_job(step, bank, company)
    entry = current[0].automation_id.split("--", 1)[0] if current else None
    for i, f in enumerate(step.fields):
        w = mine.wanted.get(f.automation_id)
        if is_current_job_box(f) and w is not None:  # the owner said which job is the current one
            if bool(f.value) != bool(w.value):
                actions.append((i, _Action(f, "check" if w.value else "uncheck")))
            continue
        if f.automation_id.split("--", 1)[0] in mine.current and field_key(f) == END_DATE_KEY:
            continue  # the current job has no end: ticking its box removes To
        if is_current_job_box(f):  # round 11: tick only the current job's box; never untick
            if current and f is current[0] and not f.value:
                actions.append((i, _Action(f, "check", entry_id=current[1].entry_id)))
            continue
        if current and f.automation_id.split("--", 1)[0] == entry and field_key(f) == END_DATE_KEY:
            # The current job has no end: ticking removes To. Never filled; asked only when it is still
            # required and empty with the box already ticked (the reread after the tick).
            if current[0].value and f.required and not f.value.strip():
                unknown.append((i, _ask(f, question_text(f, step, company))))
            continue
        if f.kind == "file" and S.HONEYPOT_ID not in f.automation_id.lower():  # round 9
            if f.required and not f.value.strip():
                if is_resume_field(f):
                    actions.append((i, _Action(f, "attach")))
                else:
                    unsupported.append(f"{company or 'The employer'} asks for another file: '{f.label}'")
            continue
        d = _decide_saved(f, w, bank) if w is not None else False
        if f.rejected:  # Workday refused what is there: as good as empty
            f = replace(f, value="", required=True)
        if d is False:
            d = _decide(f, question_text(f, step, company), bank, codes)
        if isinstance(d, _Unknown) and (alt := previous_work_question(f, company, tenant)):
            d2 = _decide(f, alt, bank, codes)  # owner decision A: the seeded answer
            d = d2 if isinstance(d2, _Action) else d
        if isinstance(d, _Action):
            actions.append((i, d))
        elif isinstance(d, _Unknown):
            unknown.append((i, d.question))
        elif isinstance(d, _Unsupported):
            unsupported.append(d.reason)
    # Several entries of one repeating section (two Education entries) taking the same saved answer
    # would all get one value: leave them to the owner.
    seen: dict[tuple, int] = {}
    for _, a in actions:
        if (inst := _instance(a.field)) and a.entry_id is not None:
            k = (inst, field_key(a.field), a.entry_id)
            seen[k] = seen.get(k, 0) + 1
            if seen[k] == 2:
                unsupported.append(f"Several {_section_name(inst)} entries need answers — fill them by hand")
    return actions, unknown, unsupported


_RESUME_SECTION = re.compile(r"(resume|cv|curriculum vitae)(\s*/\s*(resume|cv))?(\s*\d+)?", re.I)


def is_resume_field(f: FieldView) -> bool:
    """A file field in the Resume/CV section (fixture 19: fkit id `resumeAttachments--attachments`)."""
    return "resumeattachments" in f.automation_id.lower() or bool(_RESUME_SECTION.fullmatch(f.section.strip()))


def _unique(unknown: list[tuple[int, Question]]) -> tuple[Question, ...]:
    out, seen = [], set()
    for _, q in sorted(unknown, key=lambda iq: iq[0]):
        if norm(q.text) not in seen:
            seen.add(norm(q.text))
            out.append(q)
    return tuple(out)


# --- Filling ---

@runtime_checkable
class StepDriver(Protocol):
    """The DOM actions fill_step may take. There is deliberately no navigation action."""

    async def type_text(self, field: FieldView, value: str) -> None: ...

    async def clear_text(self, field: FieldView) -> None: ...

    async def choose_option(self, field: FieldView, label: str) -> None: ...

    async def prompt_options(self, field: FieldView, search: str) -> tuple[str, ...]: ...

    async def choose_prompt(self, field: FieldView, search: str, label: str) -> None: ...

    async def remove_pill(self, field: FieldView, label: str) -> None: ...

    async def check(self, field: FieldView) -> None: ...

    async def set_date(self, field: FieldView, day: int, month: int, year: int) -> None: ...

    async def attach_file(self, field: FieldView, path: str) -> None: ...


async def _apply(driver: StepDriver, a: _Action) -> None:
    if a.op == "type":
        await driver.type_text(a.field, a.value)
    elif a.op == "clear":
        await driver.clear_text(a.field)
    elif a.op == "choose":
        await driver.choose_option(a.field, a.value)
    elif a.op == "prompt":
        await driver.choose_prompt(a.field, a.value, a.label)
    elif a.op == "check":
        await driver.check(a.field)
    elif a.op == "uncheck":
        await driver.uncheck(a.field)
    elif a.op == "date" and a.day_month_year:
        await driver.set_date(a.field, *a.day_month_year)
    elif a.op == "attach":
        await driver.attach_file(a.field, a.value)


async def fill_step(page, step: StepView, bank: AnswerBank, delay: Delay, *, company: str = "",
                    tenant: str = "", resume: str | None = None) -> FillOutcome:
    """Fill one step from the bank (see the module docstring). `page` is a Playwright page (or a
    StepDriver in tests). `delay` is awaited before every DOM action, for pacing. `company` names
    whose form this is (default: the one read_step was given); consent questions carry it. `resume`
    is the file an empty, required Resume/CV field gets (round 9)."""
    if step.is_review:
        return FillOutcome((), (), None)
    company = company or step.company
    driver = page if isinstance(page, StepDriver) else PlaywrightStepDriver(page)
    planned, unknown, unsupported = _plan(step, bank, company, tenant)
    if any(a.op == "attach" for _, a in planned):
        if not resume:
            unsupported.append(ATTACH_FAILED)
        planned = [(i, replace(a, value=resume or "") if a.op == "attach" else a) for i, a in planned]
    if unsupported:
        return FillOutcome((), _unique(unknown), unsupported[0])
    ready: list[_Action] = []
    accepted: list[int] = []  # prompts that chose the intended answer by themselves (round 5)
    try:
        for i, a in planned:
            if a.op == "source":  # owner decision B on a searchable prompt, then the bank
                found = await _source_by_search(driver, a.field, delay)
                if found is not None and found[0] is None:  # the prompt chose it by itself: done
                    continue
                if found is None and (e := _saved(bank, a.value, False)) is not None:
                    a = replace(a, op="prompt", value=e.answer.strip(), entry_id=e.id)
                elif found is None:
                    if a.field.required:
                        unknown.append((i, Question(a.value, "text")))
                    continue
                else:
                    ready.append(replace(a, op="prompt", value=found[0], label=found[1]))
                    continue
            if a.op == "skills":
                picks, done = await _skill_picks(driver, a, delay)
                ready += picks
                if done and a.entry_id is not None:
                    accepted.append(a.entry_id)
                if not picks and not done:  # none of them is on this company's list
                    unknown.append((i, Question(question_text(a.field, step, company), "text")))
                continue
            if a.op != "prompt":
                ready.append(a)
                continue
            # A prompt's options exist only after a search: look first (nothing is selected), so an
            # answer matching no option is asked before anything on the step is filled. A prompt that holds
            # a wrong value is put right here, in one go: it has no search box until that value is gone.
            await delay()
            text = a.question or question_text(a.field, step, company)
            if a.old:
                await driver.remove_pill(a.field, a.old)
                await delay()
            label, chosen, options = await _look_up(driver, a, text, bank, delay)
            if not (label or chosen) and (part := _first_part(a)):
                await delay()
                shorter = replace(a, value=part)
                label, chosen, more = await _look_up(driver, shorter, text, bank, delay)
                if label and norm(label) != norm(part):  # only exactly that: nothing near a near match
                    label = None
                if label or chosen:
                    a = shorter
                else:
                    options = options or more
            if label and a.old:
                await delay()
                await driver.choose_prompt(a.field, a.value, label)
                chosen = True
            if chosen:
                if a.entry_id is not None:
                    accepted.append(a.entry_id)
                continue
            if label:
                ready.append(replace(a, label=label))
                continue
            ask = (a.field.required or a.field.rejected) and not a.keep
            if ask:
                options = options or await _browse(driver, a.field, a.value, delay)
            if a.old and not a.field.rejected:
                await delay()
                try:
                    await driver.choose_prompt(a.field, a.old, a.old)
                except FillError:  # it cannot be put back: the owner chooses
                    ask = True
            if ask:
                unknown.append((i, Question(text, "choice", options) if options else Question(text, "text")))
    except (FillError, PlaywrightError) as e:
        return FillOutcome((), _unique(unknown), _reason(e))
    if unknown:
        return FillOutcome((), _unique(unknown), None)
    filled: list[int] = list(dict.fromkeys(accepted))
    try:
        for a in ready:
            await delay()
            await _apply(driver, a)
            if a.entry_id is not None and a.entry_id not in filled:
                filled.append(a.entry_id)
    except (FillError, PlaywrightError) as e:
        return FillOutcome(tuple(filled), (), _reason(e))
    return FillOutcome(tuple(filled), (), None, reread=any(is_current_job_box(a.field) for a in ready))


def _is_history(f: FieldView) -> bool:
    """A field of one job or school in My Experience."""
    return f.automation_id.startswith(("education-", "workExperience-"))


def _first_part(a: _Action) -> str:
    """"Computer Science and Engineering" → "Computer Science": what a list without the full name of a field of
    study may have. "" for anything else, and when only one word would be left ("Electronics and …")."""
    if not a.question or field_key(a.field) != "fieldOfStudy":
        return ""
    part = re.split(r"\s+(?:and|with)\s+|\s*[&,(/]\s*", a.value.strip(), maxsplit=1, flags=re.I)[0].strip()
    return part if part != a.value.strip() and len(part.split()) > 1 else ""


async def _look_up(driver, a: _Action, text: str, bank: AnswerBank, delay: Delay) -> tuple[str | None, bool, tuple[str, ...]]:
    """Search a prompt for the action's value: (the option to pick, whether the prompt already picked the
    right one by itself, the options to offer the owner when there is none)."""
    try:
        options = await driver.prompt_options(a.field, a.value)
    except AutoChosen as auto:  # round 5: accept it only when it is exactly the answer, else undo
        if _exact_hit(a, auto.label):
            return None, True, ()
        await _undo(driver, a.field, auto.label, delay)
        if not (a.field.required or a.field.rejected) or a.keep:
            return None, False, ()
        return None, False, tuple(dict.fromkeys((auto.label, *await _browse(driver, a.field, a.value, delay))))
    if len(options) == 1:  # round 7: a lone result is taken only when it is exactly the answer
        label = options[0] if _exact_hit(a, options[0]) else None
    elif a.question:
        label = map_option(a.value, options)
    else:
        r = _resolve(bank, Question(text, "choice", options), is_consent(a.field))
        label = r.value if r is not None else (
            _pick_code(a.value, options) if field_key(a.field) == COUNTRY_CODE_KEY else None)
    return str(label) if label else None, False, options


async def _skill_picks(driver, a: _Action, delay: Delay) -> tuple[list[_Action], int]:
    """The owner's skills that this company's list has under the same name, as actions, and how many the list
    already chose by itself on the search. Skills the list doesn't have are left out; nothing close is taken."""
    picks, done = [], 0
    for skill in list(dict.fromkeys(s.strip() for s in a.value.split(",") if s.strip()))[:MAX_SKILLS]:
        await delay()
        try:
            options = await driver.prompt_options(a.field, skill)
        except AutoChosen as auto:
            if norm(auto.label) == norm(skill):
                done += 1
            else:
                await _undo(driver, a.field, auto.label, delay)
            continue
        hit = next((o for o in options if o.strip().lower() == skill.lower()), None) \
            or next((o for o in options if norm(o) and norm(o) == norm(skill)), None)
        if hit:
            picks.append(replace(a, op="prompt", value=skill, label=hit))
    return picks, done


def _exact_hit(a: _Action, hit: str) -> bool:
    """A prompt's lone or automatic hit is the saved answer itself (case and spacing aside), or the country
    phone code the answer names. No fuzzy match: "Masters" is not "Masters of Business Administration"."""
    if norm(hit) == norm(a.value):
        return True
    return field_key(a.field) == COUNTRY_CODE_KEY and _pick_code(a.value, (hit,)) == hit


async def _source_by_search(driver, f: FieldView, delay: Delay) -> tuple[str | None, str] | None:
    """(search, option) for owner decision B on a prompt; (None, option) when the prompt chose that option
    by itself (round 5). A search lists matching leaves at every level of a hierarchical picker, so one
    level of sub-lists is covered. Groups are tried in order; an automatic choice outside the group being
    searched is undone."""
    for searches, pattern in SOURCE_GROUPS:
        for search in searches:
            await delay()
            try:
                options = await driver.prompt_options(f, search)
            except AutoChosen as auto:
                if pattern.search(auto.label):
                    return None, auto.label
                await _undo(driver, f, auto.label, delay)
                continue
            for option in options:
                if pattern.search(option):
                    return search, option
    return None


async def _browse(driver, f: FieldView, answer: str, delay: Delay) -> tuple[str, ...]:
    """The saved answer found no option (TVH has no "Computer Science"): search its first word, so the
    owner picks from this list's own options instead of typing the same answer again. Nothing stays
    selected: an automatic pick is undone and offered."""
    words = re.findall(r"[^\W_]{3,}", answer)
    if not words or norm(words[0]) == norm(answer):
        return ()
    await delay()
    try:
        return await driver.prompt_options(f, words[0])
    except AutoChosen as auto:
        await _undo(driver, f, auto.label, delay)
        return (auto.label,)


async def _undo(driver, f: FieldView, label: str, delay: Delay) -> None:
    """Remove a pill the prompt chose by itself; FillError (the step stops) when it stays."""
    await delay()
    try:
        await driver.remove_pill(f, label)
    except (FillError, PlaywrightError):
        raise FillError(f"Could not undo an automatic choice in '{f.label}'") from None


def _reason(e: Exception) -> str:
    return str(e) if isinstance(e, FillError) else f"Workday form action failed: {str(e).splitlines()[0]}"


# --- Playwright driver ---

def _q(s: str) -> str:
    """A CSS string literal."""
    return json.dumps(s)


ATTACH_TIMEOUT_S = 60.0  # round 9: an attached file's name shows after its upload finishes
ATTACH_FAILED = "Could not attach the resume"
UPLOAD_UNFINISHED = "The resume upload did not finish"
RADIO_SETTLE_S = 1.0  # round 6: time for a React radio to show its new state after a click


async def _poll(check, timeout_s: float):
    """Await `check()` until it returns something truthy or the timeout passes; returns the last value."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_s
    while True:
        got = await check()
        if got or loop.time() >= deadline:
            return got
        await asyncio.sleep(POLL_SECONDS)


class PlaywrightStepDriver:
    def __init__(self, page) -> None:
        self._page = page

    def _wrapper(self, automation_id: str):
        aid = automation_id
        return self._page.locator(
            f"[{S.FKIT_ATTR}={_q(aid)}], [data-automation-id={_q(S.FORM_FIELD_PREFIX + aid)}], "
            f"{S.FORM_FIELD}:has([id={_q(aid)}])").first

    async def _text_box(self, f: FieldView):
        """The text control read_step read: the first shown textarea, else the first shown input (one
        shared picker, so reading and writing never target different controls)."""
        wrapper = self._wrapper(f.automation_id)
        try:
            i = await wrapper.evaluate(_PICK_TEXT_JS, _JS_ARGS, timeout=ACTION_TIMEOUT_MS)
        except PlaywrightError as e:
            raise FillError(f"'{f.label}' is no longer on the page") from e
        if i < 0:
            raise FillError(f"'{f.label}' has no text box to type into")
        return wrapper.locator(S.TEXT_CONTROL).nth(i)

    async def type_text(self, f: FieldView, value: str) -> None:
        box = await self._text_box(f)
        try:
            await box.click(timeout=ACTION_TIMEOUT_MS)
            await box.fill("", timeout=ACTION_TIMEOUT_MS)
            if len(value) > PASTE_OVER:  # a job description: pasted, as a person would
                await box.fill(value, timeout=ACTION_TIMEOUT_MS)
            else:
                await box.press_sequentially(value, delay=random.randint(*TYPE_DELAY_MS),
                                             timeout=ACTION_TIMEOUT_MS + len(value) * TYPE_DELAY_MS[1])
            got = await box.input_value(timeout=ACTION_TIMEOUT_MS)
            await box.blur(timeout=ACTION_TIMEOUT_MS)
        except PlaywrightError as e:
            raise FillError(f"Could not type into '{f.label}'") from e
        if got != value:
            raise FillError(f"Typed value did not appear in '{f.label}'")

    async def clear_text(self, f: FieldView) -> None:
        box = await self._text_box(f)
        try:
            await box.click(timeout=ACTION_TIMEOUT_MS)
            await box.fill("", timeout=ACTION_TIMEOUT_MS)
            got = await box.input_value(timeout=ACTION_TIMEOUT_MS)
            await box.blur(timeout=ACTION_TIMEOUT_MS)
        except PlaywrightError as e:
            raise FillError(f"Could not clear '{f.label}'") from e
        if got:
            raise FillError(f"'{f.label}' did not clear")

    # Dropdowns (§4): options exist only after a click, in a popper at the end of body.

    async def _open_listbox(self, button):
        await button.click(timeout=ACTION_TIMEOUT_MS)

        async def listbox():
            lid = await button.get_attribute("aria-controls")
            if not lid:
                return None
            lb = self._page.locator(S.LISTBOX_BY_ID.format(id=_q(lid)))
            return lb if await lb.locator(S.LISTBOX_OPTION).count() else None
        return await _poll(listbox, LISTBOX_TIMEOUT_S)

    async def _close_listbox(self, button) -> None:
        """Escape (unobserved, the usual listbox key); a second click on the button if it stays open."""
        async def closed():
            return await button.get_attribute("aria-expanded") != "true"
        try:
            if await closed():
                return
            await button.press("Escape", timeout=ACTION_TIMEOUT_MS)
            if not await _poll(closed, CLOSE_TIMEOUT_S):
                await button.click(timeout=ACTION_TIMEOUT_MS)
                await _poll(closed, CLOSE_TIMEOUT_S)
        except PlaywrightError:
            pass

    @staticmethod
    async def _button_state(button) -> tuple[str, str]:
        try:
            return (await button.inner_text(timeout=ACTION_TIMEOUT_MS)).strip(), \
                (await button.get_attribute("value", timeout=ACTION_TIMEOUT_MS)) or ""
        except PlaywrightError:
            return "", ""

    async def listbox_options(self, automation_id: str, label: str) -> tuple[str, ...]:
        """Open a dropdown, read its options, close it. FillError when that changed its value."""
        button = self._wrapper(automation_id).locator(S.LISTBOX_BUTTON).first
        before = await self._button_state(button)
        texts: list[str] = []
        try:
            lb = await self._open_listbox(button)
            if lb is not None:
                texts = await lb.locator(S.LISTBOX_OPTION).evaluate_all(
                    "els => els.filter(e => e.getAttribute('data-value') && e.getAttribute('aria-disabled') !== 'true')"
                    ".map(e => e.textContent.replace(/\\s+/g, ' ').trim())")
        except PlaywrightError:
            texts = []
        finally:
            await self._close_listbox(button)
        if await self._button_state(button) != before:
            raise FillError(f"Reading options changed '{label}'")
        return tuple(t for t in texts if t)

    async def _choose_radio(self, f: FieldView, label: str) -> bool:
        """Click the radio whose label is `label` and check it took. False when the field has no radios."""
        wrapper = self._wrapper(f.automation_id)
        radios = wrapper.locator(S.RADIO)
        try:
            labels = await radios.evaluate_all(_RADIO_LABELS_JS, _JS_ARGS)
        except PlaywrightError as e:
            raise FillError(f"'{f.label}' is no longer on the page") from e
        if not labels:
            return False
        if label not in labels:
            raise FillError(f"'{f.label}' has no option '{label}'")
        radio = radios.nth(labels.index(label))

        async def on():
            return await radio.evaluate("r => r.checked || r.getAttribute('aria-checked') === 'true'")
        # Round 6 (live Haleon): React-controlled radios ignore a click on the bare input. Click the
        # option's label (label[for=id] inside the field, page-wide as a fallback, else an enclosing label),
        # give React a moment; the input itself only if the label could not be clicked; then Space on the
        # focused input once (round 7).
        try:
            rid = await radio.get_attribute("id")
            target = None
            if rid:
                for scope in (wrapper, self._page):
                    found = scope.locator(f"label[for={_q(rid)}]").first
                    if await found.count():
                        target = found
                        break
            if target is None:
                enclosing = radio.locator("xpath=ancestor::label[1]")
                target = enclosing if await enclosing.count() else None
        except PlaywrightError as e:
            raise FillError(f"Could not choose '{label}' in '{f.label}'") from e
        chosen, label_clicked = False, False
        for attempt in ("label", "input", "space"):
            try:
                if attempt == "label":
                    if target is None:
                        continue
                    await target.click(timeout=ACTION_TIMEOUT_MS)
                    label_clicked = True
                elif attempt == "input":
                    if label_clicked:  # the input only when there was no label to click
                        continue
                    await radio.click(timeout=ACTION_TIMEOUT_MS)
                else:
                    await radio.focus(timeout=ACTION_TIMEOUT_MS)
                    await radio.press(" ", timeout=ACTION_TIMEOUT_MS)
            except PlaywrightError:
                continue
            try:
                chosen = await _poll(on, RADIO_SETTLE_S)
            except PlaywrightError as e:
                raise FillError(f"Could not choose '{label}' in '{f.label}'") from e
            if chosen:
                return True
        if not chosen:
            raise FillError(f"'{label}' did not stay chosen in '{f.label}'")
        return True

    async def choose_option(self, f: FieldView, label: str) -> None:
        if await self._choose_radio(f, label):
            return
        button = self._wrapper(f.automation_id).locator(S.LISTBOX_BUTTON).first
        try:
            lb = await self._open_listbox(button)
            if lb is None:
                raise FillError(f"The options of '{f.label}' did not open")
            options = lb.locator(S.LISTBOX_OPTION)
            texts = [t.strip() for t in await options.all_inner_texts()]
            if label not in texts:
                await self._close_listbox(button)
                raise FillError(f"'{label}' is no longer an option of '{f.label}'")
            await options.nth(texts.index(label)).click(timeout=ACTION_TIMEOUT_MS)

            async def chosen():
                return (await button.inner_text(timeout=ACTION_TIMEOUT_MS)).strip() == label
            if not await _poll(chosen, LISTBOX_TIMEOUT_S):
                raise FillError(f"Could not choose '{label}' for '{f.label}'")
        except PlaywrightError as e:
            raise FillError(f"Could not choose '{label}' for '{f.label}'") from e

    # Searchable prompts (§4): virtualised list, so options are found by a server search.

    async def _prompt(self, f: FieldView):
        container = self._wrapper(f.automation_id).locator(S.PROMPT_CONTAINER).first
        if not await container.count():
            raise FillError(f"'{f.label}' offers no options to choose from")
        cid = await container.get_attribute("id") or ""
        return container, container.locator(S.PROMPT_INPUT).first, self._page.locator(S.PROMPT_POPUP.format(id=_q(cid)))

    async def _search(self, f: FieldView, search: str):
        """Type a search and press Enter. Returns (container, box, popup, result labels, auto) where `auto`
        is a pill the prompt added by itself (round 5, Haleon: its single hit chosen on Enter), else None."""
        container, box, popup = await self._prompt(f)
        before = await self._pills(container)
        await box.click(timeout=ACTION_TIMEOUT_MS)
        await box.fill("", timeout=ACTION_TIMEOUT_MS)
        await box.press_sequentially(search, delay=random.randint(*TYPE_DELAY_MS),
                                     timeout=ACTION_TIMEOUT_MS + len(search) * TYPE_DELAY_MS[1])
        await box.press("Enter", timeout=ACTION_TIMEOUT_MS)  # server search, "Search Results (n)" (#217-#218)

        async def results():
            if await self._pills(container) != before:  # chose something by itself: no list to wait for
                return True
            if not await popup.count() or await popup.get_attribute(S.PROMPT_BUSY_ATTR) == "true":
                return False
            return await self._list_title(popup) in (S.PROMPT_RESULTS_TITLE, S.PROMPT_NO_MATCH_TITLE)
        await _poll(results, PROMPT_TIMEOUT_S)  # no "Search Results" header in time: use what is listed
        new = [p for p in await self._pills(container) if p not in before]
        if new:
            return container, box, popup, (), new[0]
        if _is_history(f) and await self._list_title(popup) == S.PROMPT_NO_MATCH_TITLE:
            return container, box, popup, (), None  # what is listed under it are not results
        labels = await popup.locator(S.PROMPT_OPTION).evaluate_all(
            "els => els.map(e => (e.getAttribute('data-automation-label') || e.textContent).trim())")
        return container, box, popup, tuple(x for x in labels if x), None

    @staticmethod
    async def _list_title(popup) -> str:
        title = popup.locator(S.PROMPT_TITLE)
        return (await title.first.inner_text()).strip() if await title.count() else ""

    async def _click_outside(self) -> bool:
        """Click a page heading that nothing covers (Workday lists close on a click outside them).
        Headings are plain text, so the click changes nothing else. False when none is clear."""
        headings = self._page.locator(S.OUTSIDE_CLICK_TARGETS)
        for i in range(await headings.count()):
            h = headings.nth(i)
            clear = await h.evaluate("""el => {
                const r = el.getBoundingClientRect();
                if (!r.width || !r.height) return false;
                el.scrollIntoView({block: 'center'});
                const s = el.getBoundingClientRect(), hit = document.elementFromPoint(s.left + s.width / 2, s.top + s.height / 2);
                return !!hit && el.contains(hit);
            }""")
            if clear:
                await h.click(timeout=ACTION_TIMEOUT_MS)
                return True
        return False

    @staticmethod
    async def _pills(container) -> list[str]:
        return await container.locator(S.PROMPT_PILL).evaluate_all(
            "els => els.map(e => (e.getAttribute('data-automation-label') || e.textContent).trim())")

    async def prompt_options(self, f: FieldView, search: str) -> tuple[str, ...]:
        """Search a prompt and list the results without selecting. AutoChosen when the search itself
        selected something (round 5, Haleon: a unique result picked on Enter): the caller accepts or undoes
        it. FillError when the pills changed some other way."""
        try:
            container, _, _ = await self._prompt(f)
            before = await self._pills(container)
            _, box, popup, labels, auto = await self._search(f, search)
        except PlaywrightError as e:
            log.warning("Workday list %r: %s", f.label, str(e).splitlines()[0])
            raise FillError(f"Could not search the options of '{f.label}'") from e
        if auto is None:
            try:
                await box.fill("", timeout=ACTION_TIMEOUT_MS)  # leave nothing behind: no selection, no search
                await box.press("Escape", timeout=ACTION_TIMEOUT_MS)
                closed = await _poll(lambda: _gone(popup), CLOSE_TIMEOUT_S)
                if not closed and await self._click_outside():  # live Verizon: this list ignores Escape
                    closed = await _poll(lambda: _gone(popup), CLOSE_TIMEOUT_S)
            except PlaywrightError as e:
                raise FillError(f"Could not search the options of '{f.label}'") from e
            if not closed:  # left open, it covers the fields next to it and their clicks fail
                raise FillError(f"The options list of '{f.label}' did not close")
        else:
            await self._dismiss(box)
        try:
            after = await self._pills(container)
        except PlaywrightError as e:
            raise FillError(f"Could not search the options of '{f.label}'") from e
        new = [p for p in after if p not in before]
        if new:
            raise AutoChosen(f.label, new[0])
        if after != before:
            raise FillError(f"Reading options changed '{f.label}'")
        return labels

    @staticmethod
    async def _dismiss(box) -> None:
        """Best effort: close whatever the prompt still shows after choosing by itself."""
        try:
            if await box.is_visible():
                await box.press("Escape", timeout=ACTION_TIMEOUT_MS)
        except PlaywrightError:
            pass

    async def remove_pill(self, f: FieldView, label: str) -> None:
        """Remove the pill `label` from this prompt (its DELETE_charm; Delete on the pill as a fallback)
        and check it is gone. FillError when it stays."""
        reason = f"Could not undo an automatic choice in '{f.label}'"
        try:
            container, box, _ = await self._prompt(f)
            item = container.locator(S.PROMPT_SELECTED_ITEM).filter(
                has=self._page.locator(f"{S.PROMPT_OPTION_ANY}[data-automation-label={_q(label)}]")).first

            async def gone():
                return label not in await self._pills(container)
            if await gone():
                return
            charm = item.locator(S.PROMPT_DELETE)
            try:
                await charm.first.click(timeout=ACTION_TIMEOUT_MS)
            except PlaywrightError:
                await item.click(timeout=ACTION_TIMEOUT_MS)
                await item.press("Delete", timeout=ACTION_TIMEOUT_MS)
            ok = await _poll(gone, LISTBOX_TIMEOUT_S)
            await self._dismiss(box)
        except PlaywrightError as e:
            raise FillError(reason) from e
        if not ok:
            raise FillError(reason)

    async def choose_prompt(self, f: FieldView, search: str, label: str) -> None:
        try:
            container, box, popup, labels, auto = await self._search(f, search)
            if auto == label:  # chose the wanted option by itself (round 5)
                return
            if auto is not None:
                await self.remove_pill(f, auto)
                raise FillError(f"'{f.label}' chose '{auto}' by itself instead of '{label}'")
            if label not in labels:
                raise FillError(f"'{label}' is no longer an option of '{f.label}'")
            await popup.locator(f"{S.PROMPT_OPTION}[data-automation-label={_q(label)}]").first.click(
                timeout=ACTION_TIMEOUT_MS)

            async def picked_or_opened():
                return label in await self._pills(container) or await self._sub_list(popup, label)
            await _poll(picked_or_opened, LISTBOX_TIMEOUT_S)
            if label in await self._pills(container):
                if f.kind == "multi":  # this list stays open after a choice and would cover the next fields
                    await self._dismiss(box)
                    if not await _poll(lambda: _gone(popup), CLOSE_TIMEOUT_S):
                        await self._click_outside()
                return
            if _is_source(f) and await self._sub_list(popup, label):  # B1: a group, not an answer
                await self._choose_leaf(f, container, popup, label)
                return
            raise FillError(f"Could not choose '{label}' for '{f.label}'")
        except PlaywrightError as e:
            raise FillError(f"Could not choose '{label}' for '{f.label}'") from e

    @staticmethod
    async def _sub_list(popup, label: str) -> bool:
        """The click on `label` opened its own list (a back arrow and `label` as the list's title)."""
        title = popup.locator(S.PROMPT_TITLE)
        return await title.count() > 0 and (await title.first.inner_text()).strip() == label

    @staticmethod
    async def _read_list(popup, until: str | None = None) -> tuple[str, ...]:
        """Every option of the open list, top to bottom: a long one keeps only the rows in view in the page
        (Salesforce: 14 of 30), so it is scrolled. With `until`, stops where that option is in the page."""
        box = popup.locator(S.PROMPT_LIST).first
        seen: dict[str, None] = {}
        await box.evaluate("el => { el.scrollTop = 0; }")
        for _ in range(LIST_SCROLLS):
            await asyncio.sleep(LIST_DRAW_S)
            rows = await popup.locator(S.PROMPT_OPTION).evaluate_all(
                "els => els.map(e => (e.getAttribute('data-automation-label') || e.textContent).trim())")
            seen.update(dict.fromkeys(x for x in rows if x))
            if until in rows or not await box.evaluate(
                    "el => { const y = el.scrollTop; el.scrollTop = y + el.clientHeight * 0.8; return el.scrollTop > y; }"):
                break
        return tuple(seen)

    async def _choose_leaf(self, f: FieldView, container, popup, group: str) -> None:
        """B1: "How did you hear about us?" option `group` opened a list of its own (dentsu: Job Board →
        Job Sites → LinkedIn, Indeed, …): choose in it by owner decision B, else its "Other"."""
        leaves = await self._read_list(popup)
        leaf = source_leaf(leaves)
        if leaf is None:
            raise FillError(f"'{group}' in '{f.label}' lists nothing to choose: {', '.join(leaves[:6])}")
        await self._read_list(popup, leaf)
        await popup.locator(f"{S.PROMPT_OPTION}[data-automation-label={_q(leaf)}]").first.click(
            timeout=ACTION_TIMEOUT_MS)

        async def picked():
            return leaf in await self._pills(container)
        if not await _poll(picked, LISTBOX_TIMEOUT_S):
            raise FillError(f"Could not choose '{leaf}' under '{group}' for '{f.label}'")

    async def check(self, f: FieldView) -> None:
        await self._tick(f, True)

    async def uncheck(self, f: FieldView) -> None:
        await self._tick(f, False)

    async def _tick(self, f: FieldView, on: bool) -> None:
        wrapper = self._wrapper(f.automation_id)
        box = wrapper.locator(S.CHECKBOX).first

        async def done():
            return (await box.is_checked() or await box.get_attribute("aria-checked") == "true") is on
        try:
            if await done():
                return
            try:
                await box.click(timeout=ACTION_TIMEOUT_MS)
            except PlaywrightError:  # a styled box may cover the input: its label toggles it too
                bid = await box.get_attribute("id")
                await wrapper.locator(f"label[for={_q(bid or '')}]").first.click(timeout=ACTION_TIMEOUT_MS)
            if not await _poll(done, CLOSE_TIMEOUT_S):
                raise FillError(f"Could not {'tick' if on else 'untick'} '{f.label}'")
        except PlaywrightError as e:
            raise FillError(f"Could not {'tick' if on else 'untick'} '{f.label}'") from e

    async def attach_file(self, f: FieldView, path: str) -> None:
        """Round 9: put exactly one file (the resume, byte for byte) on the field's file input, then wait
        (bounded) until the field lists it, and only it, by name, and (round 10) until it has finished
        uploading: the name shows at once, the item's loading dots go when the upload is done."""
        wrapper = self._wrapper(f.automation_id)
        name = Path(path).name
        try:
            box = wrapper.locator(S.FILE_UPLOAD_INPUT)
            box = box.first if await box.count() else wrapper.locator(S.FILE_INPUT).first
            await box.set_input_files(path, timeout=ACTION_TIMEOUT_MS)
            loop = asyncio.get_running_loop()
            deadline = loop.time() + ATTACH_TIMEOUT_S
            while True:
                names = [n.strip() for n in await wrapper.locator(S.FILE_ITEM_NAME).all_inner_texts()]
                if names == [name]:
                    break
                if any(n and n != name for n in names) or loop.time() >= deadline:
                    raise FillError(ATTACH_FAILED)
                await asyncio.sleep(POLL_SECONDS)
            while await _uploading(wrapper):
                if loop.time() >= deadline:
                    raise FillError(UPLOAD_UNFINISHED)
                await asyncio.sleep(POLL_SECONDS)
        except PlaywrightError as e:
            raise FillError(ATTACH_FAILED) from e

    async def set_date(self, f: FieldView, day: int, month: int, year: int) -> None:
        """Type the date into Workday's segmented spinbuttons (fixture 18). They are React-controlled
        and each is covered by its display div, so fill() and clicks on the input do nothing: click
        the first section's display to focus its input, type its digits (day/month as 2, year as 4),
        and move on in the widget's own section order — Workday advances by itself after a full
        section, else ArrowRight (the field's help text), else a click on the next display. Checked
        through each input's value/aria-valuetext; one retry, then FillError. The calendar is never
        used."""
        wrapper = self._wrapper(f.automation_id).locator(S.DATE_WRAPPER).first
        wanted = {"Day": (day, 2), "Month": (month, 2), "Year": (year, 4)}
        try:
            ids = await wrapper.locator(S.DATE_SECTION_INPUT).evaluate_all(
                "els => els.map(e => e.getAttribute('data-automation-id'))")
            parts = [m.group(1) for m in (re.fullmatch(r"dateSection(Day|Month|Year)-input", i or "") for i in ids)
                     if m]
            if not parts:
                raise FillError(f"Could not set the date in '{f.label}'")
            for _ in range(2):
                for n, part in enumerate(parts):
                    await self._date_section_focus(wrapper, part, first=n == 0)
                    value, width = wanted[part]
                    await self._page.keyboard.type(f"{value:0{width}d}", delay=random.randint(*TYPE_DELAY_MS))
                if all([await self._date_section_value(wrapper, p) == wanted[p][0] for p in parts]):
                    return
        except PlaywrightError as e:
            raise FillError(f"Could not set the date in '{f.label}'") from e
        raise FillError(f"Could not set the date in '{f.label}'")

    async def _date_section_focus(self, wrapper, part: str, *, first: bool) -> None:
        box = _date_section(wrapper, part)
        has_focus = "e => document.activeElement === e"
        if not first:
            for _ in range(5):  # Workday may move focus after the previous section's last digit
                if await box.evaluate(has_focus):
                    return
                await asyncio.sleep(0.1)
            await self._page.keyboard.press("ArrowRight")
            if await box.evaluate(has_focus):
                return
        display = wrapper.locator(S.DATE_SECTION_DISPLAY.format(part=part)).first
        if await display.count():
            await display.click(timeout=ACTION_TIMEOUT_MS)
        else:
            await box.click(timeout=ACTION_TIMEOUT_MS)
        if not await box.evaluate(has_focus):
            await box.focus(timeout=ACTION_TIMEOUT_MS)

    async def _date_section_value(self, wrapper, part: str) -> int | None:
        box = _date_section(wrapper, part)
        for got in (await box.input_value(timeout=ACTION_TIMEOUT_MS), await box.get_attribute("aria-valuetext")):
            got = (got or "").strip()
            if got.isdigit():
                return int(got)
        return None


async def _uploading(wrapper) -> bool:
    """An attached file in this field is still uploading (round 10, see S.FILE_LOADING_DOTS)."""
    items = wrapper.locator(S.FILE_UPLOAD_ITEM)
    if await items.locator(S.FILE_LOADING_DOTS).count():
        return True
    messages = await items.locator(S.FILE_LIVE_MESSAGE).all_inner_texts()
    return any(re.search(S.FILE_LOADING_RE, m, re.I) for m in messages)


def _date_section(wrapper, part: str):
    return wrapper.locator(f'[data-automation-id="dateSection{part}-input"]').first


async def _gone(locator) -> bool:
    return not await locator.count()


# --- Reading ---

# Shared by read_step and the driver, so both pick the same controls (one source of truth).
_JS_HELPERS = r"""
  const clean = t => (t || '').replace(/\s+/g, ' ').trim();
  const shown = e => !!e && !e.closest(s.hiddenAncestor) && e.getClientRects().length > 0 && !e.disabled;
  // Text boxes must also not sit in a visually hidden container (off screen, transparent, 1px):
  // honeypots hide that way (notes §2).
  const visible = e => {
    if (!shown(e)) return false;
    const r = e.getBoundingClientRect();
    // document coordinates: the page may be scrolled
    if (r.right + scrollX <= 0 || r.bottom + scrollY <= 0 || (r.width <= 1 && r.height <= 1)) return false;
    for (let n = e; n && n.nodeType === 1; n = n.parentElement) {
      const st = getComputedStyle(n);
      if (st.visibility === 'hidden' || st.opacity === '0') return false;
    }
    return true;
  };
  const labelText = e => {
    const l = e.id ? document.querySelector(s.labelFor.replace('{id}', CSS.escape(e.id))) : null;
    return clean((l ? l.textContent : '') + ' ' + (e.id || '') + ' ' + (e.getAttribute('aria-label') || ''));
  };
  const isHoneypot = e => e.matches(s.honeypot)
    || (e.getAttribute('name') === s.honeypotName && labelText(e).toLowerCase().includes(s.honeypotLabel));
  // A required marker in a label / legend: <abbr>*</abbr>, a span or abbr holding only "*", or text ending "*".
  const starred = el => !!el && (!!el.querySelector(s.mark)
    || [...el.querySelectorAll('span, abbr')].some(e => clean(e.textContent) === '*')
    || /\*$/.test(clean(el.textContent)));
  // A radio's own label: label[for=id] inside its field first, page-wide only as a fallback (round 7).
  const radioLabelEl = r => {
    if (!r.id) return r.closest('label');
    const q = s.labelFor.replace('{id}', CSS.escape(r.id));
    const w = r.closest(s.field);
    return (w && w.querySelector(q)) || document.querySelector(q) || r.closest('label');
  };
  const radioLabel = r => {
    const l = radioLabelEl(r);
    return clean(l ? l.textContent : (r.getAttribute('aria-label') || r.value || ''));
  };
  const pickText = w => {
    const all = [...w.querySelectorAll(s.textControl)].filter(e => visible(e) && !isHoneypot(e));
    return all.find(e => e.matches(s.textarea)) || all.find(e => e.tagName === 'INPUT') || null;
  };
"""
_RADIO_LABELS_JS = "(radios, s) => {" + _JS_HELPERS + """
  return radios.map(radioLabel);
}"""
_PICK_TEXT_JS = "(w, s) => {" + _JS_HELPERS + """
  const c = pickText(w);
  return c ? [...w.querySelectorAll(s.textControl)].indexOf(c) : -1;
}"""
_READ_JS = "(s) => {" + _JS_HELPERS + r"""
  const unmarked = el => {
    if (!el) return '';
    const c = el.cloneNode(true);
    c.querySelectorAll(s.mark).forEach(a => a.remove());
    return clean(c.textContent).replace(/\s*\*$/, '');
  };
  const titleEl = document.querySelector(s.title);
  const title = titleEl ? clean(titleEl.textContent) : '';
  const review = !!document.querySelector(s.review);
  let root = null;
  for (const c of s.containers) { root = document.querySelector(c); if (root) break; }
  root = root || document.querySelector(s.root);
  const fields = [];
  if (!root || review) return {title, review, intro: '', fields};
  const intro = [...root.querySelectorAll(s.instructions)].map(n => clean(n.textContent)).filter(Boolean).join(' ');
  for (const w of root.querySelectorAll(s.field)) {
    if (w.parentElement && w.parentElement.closest(s.field)) continue;
    if ([...w.querySelectorAll(s.anyInput)].some(isHoneypot)) continue;
    if (w.querySelector(s.password)) continue;  // account fields: signing in is the caller's job
    const key = w.getAttribute('data-automation-id').slice(s.prefix.length);
    let kind = null, control = null, value = '', listbox = false, options = [], radioGroup = null;
    const btn = w.querySelector(s.listbox), prompt = w.querySelector(s.prompt);
    const radioEls = [...w.querySelectorAll(s.radio)].filter(r => {
      const l = radioLabelEl(r);
      return shown(r) || (l && shown(l));  // styled radios hide the input behind their label
    });
    const dateEl = w.querySelector(s.date), file = w.querySelector(s.file);
    if (btn) {
      kind = 'choice'; control = btn; listbox = true;
      value = btn.getAttribute('value') ? clean(btn.textContent) : '';
    } else if (prompt) {
      control = prompt.querySelector(s.promptInput) || prompt;
      kind = s.multiKeys.includes(key) ? 'multi' : 'choice';
      value = [...prompt.querySelectorAll(s.pill)].map(p => p.getAttribute('data-automation-label') || clean(p.textContent)).join(', ');
    } else if (dateEl) {
      kind = 'date'; control = dateEl;
      // round 7: the widget's granularity, carried in options: a day box = full date, else month/year
      options = [dateEl.querySelector(s.day) ? 'date' : dateEl.querySelector(s.month) ? 'month' : 'year'];
      value = [s.day, s.month, s.year].map(q => dateEl.querySelector(q)).filter(Boolean)
        .map(i => clean(i.value)).filter(Boolean).join('/');
    } else if (file) {
      kind = 'file'; control = w.querySelector(s.selectFiles) || file;
      value = [...w.querySelectorAll(s.fileName)].map(e => clean(e.textContent)).join(', ');
    } else if (radioEls.length) {
      // A radio group (round 3, Haleon "Have you worked for Haleon in the past?"): one choice.
      kind = 'choice';
      radioGroup = w.querySelector(s.radioGroup) || radioEls[0].closest('fieldset') || w;
      control = radioGroup;
      options = radioEls.map(radioLabel);
      const on = radioEls.find(r => r.checked || r.getAttribute('aria-checked') === 'true');
      value = on ? radioLabel(on) : '';
    } else {
      const text = pickText(w);
      const box = [...w.querySelectorAll(s.checkbox)].find(shown);
      if (text && text.matches(s.textarea)) { kind = 'text'; control = text; value = text.value; }
      else if (box) { kind = 'checkbox'; control = box; value = (box.checked || box.getAttribute('aria-checked') === 'true') ? 'true' : ''; }
      else if (text) { kind = text.type === 'number' ? 'number' : 'text'; control = text; value = text.value; }
    }
    const cid = control ? (control.id || '') : '';
    let labelEl = (cid && w.querySelector(s.labelFor.replace('{id}', CSS.escape(cid))))
      || w.querySelector(s.legend) || w.querySelector(s.label);
    if (radioGroup) {  // the question, never one radio's own label
      const by = radioGroup.getAttribute('aria-labelledby');
      const isRadioLabel = l => !!l.querySelector(s.radio) || radioEls.some(r => r.id && l.getAttribute('for') === r.id);
      labelEl = w.querySelector(s.legend) || (by && document.getElementById(by))
        || [...w.querySelectorAll(s.label)].find(l => !isRadioLabel(l)) || null;
    }
    const aria = control ? (control.getAttribute('aria-label') || '') : '';
    const label = unmarked(labelEl) || clean(aria.replace(/ Required$/, '')) || key;
    const group = w.closest(s.section);
    const heading = group && document.getElementById(group.getAttribute('aria-labelledby'));
    const section = heading ? clean(heading.textContent) : '';
    const aid = w.getAttribute(s.fkit) || key || cid;
    if (!aid) continue;
    if (!kind || !shown(kind === 'file' ? w : control)) {
      // A field read_step cannot use (a radio group, a hidden checkbox behind a styled box): report it
      // when it is required, so the step is not taken as complete.
      const marked = [...w.querySelectorAll(s.label + ', ' + s.legend)].some(starred)
        || !!w.querySelector(s.requiredDescendant)
        || [...w.querySelectorAll(s.ariaLabelled)].some(e => e.getAttribute('aria-label').endsWith(s.requiredSuffix));
      if (shown(w) && marked) fields.push({aid, label, kind: 'unsupported', required: true, value: '', listbox: false, section});
      continue;
    }
    // Required (round 3, hardened): any marker shape in the label/legend, aria-required or `required` on
    // the control, the group, or any of its radios, or " Required" at the end of an aria-label.
    const required = starred(labelEl) || control.getAttribute('aria-required') === 'true' || control.required === true
      || control.hasAttribute('required') || aria.endsWith(s.requiredSuffix)
      || radioEls.some(r => r.required || r.getAttribute('aria-required') === 'true')
      || (!!radioGroup && !!radioGroup.closest('[aria-required="true"]'));
    fields.push({aid, label, kind, required, value: (value || '').trim(), listbox, section, options});
  }
  return {title, review, intro, fields};
}"""
_JS_ARGS = {
    "title": S.STEP_TITLE, "review": S.REVIEW_PAGE, "containers": list(S.STEP_CONTAINERS), "root": S.APPLY_FLOW_ROOT,
    "field": S.FORM_FIELD, "prefix": S.FORM_FIELD_PREFIX, "fkit": S.FKIT_ATTR, "mark": S.REQUIRED_MARK,
    "requiredSuffix": S.REQUIRED_SUFFIX, "requiredDescendant": S.REQUIRED_DESCENDANT,
    "listbox": S.LISTBOX_BUTTON, "prompt": S.PROMPT_CONTAINER,
    "promptInput": S.PROMPT_INPUT, "pill": S.PROMPT_PILL, "multiKeys": sorted(S.MULTI_PROMPT_KEYS),
    "date": S.DATE_WRAPPER, "day": S.DATE_DAY, "month": S.DATE_MONTH, "year": S.DATE_YEAR,
    "file": S.FILE_INPUT, "selectFiles": S.SELECT_FILES_BUTTON, "fileName": S.FILE_ITEM_NAME,
    "checkbox": S.CHECKBOX, "textControl": S.TEXT_CONTROL, "textarea": S.TEXTAREA,
    "label": S.FIELD_LABEL, "legend": S.FIELD_LEGEND, "labelFor": S.LABEL_FOR,
    "password": S.PASSWORD_INPUT, "honeypot": S.HONEYPOT, "anyInput": S.ANY_INPUT,
    "hiddenAncestor": S.HIDDEN_ANCESTOR, "ariaLabelled": S.ARIA_LABELLED, "honeypotName": S.HONEYPOT_NAME, "honeypotLabel": S.HONEYPOT_LABEL_TEXT,
    "section": S.SECTION_GROUP, "instructions": S.INSTRUCTIONAL_TEXT,
    "radio": S.RADIO, "radioGroup": S.RADIO_GROUP,
}
_PENDING_JS = """
(s) => {
  // A section still loading (TVH's My Information): Workday shows "Loading" text next to an
  // aria-hidden skeleton, and may still set defaults (Country) while it does.
  const root = document.querySelector(s.root) || document.body;
  const skeleton = [...root.querySelectorAll('div')].some(d => d.childElementCount === 0
    && d.textContent.trim() === 'Loading' && d.nextElementSibling
    && d.nextElementSibling.getAttribute('aria-hidden') === 'true');
  if (skeleton) return true;
  const q = document.querySelector(s.questions);
  if (q && !q.querySelector(s.field)) return true;
  const exp = document.querySelector(s.myExp);
  const edu = exp && exp.querySelector(s.education);
  return !!edu && !edu.querySelector(s.field) && !edu.querySelector(s.add);
}
"""
_PENDING_ARGS = {"questions": S.QUESTIONS_PAGE, "field": S.FORM_FIELD, "myExp": S.MY_EXPERIENCE_PAGE,
                 "education": S.EDUCATION_SECTION, "add": S.ADD_BUTTON, "root": S.APPLY_FLOW_ROOT}


async def _read_pause() -> None:
    await asyncio.sleep(random.uniform(*READ_PAUSE_SECONDS))


async def read_step(page, *, company: str = "", delay: Delay | None = None) -> StepView:
    """The step on screen: title, Review marker, intro text and its fields. Each dropdown is opened
    once to read its options and closed again (Escape), with `delay` (default 0.3-0.8 s) before each.
    Prompts list no options here. Waits (bounded) for the late-rendering Education section and
    Application Questions. `company` is kept on the StepView for consent questions.

    Raises FillError when opening a dropdown changed its value: nothing on the step is trusted then."""
    delay = delay or _read_pause

    async def settled():
        return not await page.evaluate(_PENDING_JS, _PENDING_ARGS)
    await _poll(settled, LATE_CONTENT_TIMEOUT_S)
    data = await page.evaluate(_READ_JS, _JS_ARGS)
    if data["review"]:
        return StepView(data["title"], (), True, company=company)
    driver = PlaywrightStepDriver(page)
    fields = []
    for r in data["fields"]:
        options = tuple(r.get("options") or ())  # radio groups list theirs
        if r["listbox"]:
            await delay()
            options = await driver.listbox_options(r["aid"], r["label"])
        fields.append(FieldView(r["aid"], r["label"], r["kind"], options, r["required"], r["value"], r["section"]))
    return StepView(data["title"], tuple(fields), False, data["intro"], company)

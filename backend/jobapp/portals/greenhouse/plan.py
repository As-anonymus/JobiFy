"""Plan a Greenhouse application from the job's public question list (Job Board API ?questions=true)
before any page opens: every field is filled from the answer bank, or the owner is asked first."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from jobapp.answers import AnswerBank, Question, norm

COVER_LETTER_REQUIRED = "Cover letter required — apply on the company site"
FillKind = Literal["text", "choice", "multi", "file", "location", "check"]

# Standard Greenhouse fields and the answer-bank entry each comes from.
_STANDARD = {"first_name": "First name", "last_name": "Last name", "phone": "Phone number"}
_SKIP = {"preferred_name", "resume_text", "cover_letter", "cover_letter_text"}
# A question the bank may hold under another label (tried after the question's own text).
_ALIASES = ((re.compile(r"\blinkedin\b"), "LinkedIn URL"),
            (re.compile(r"\b(city|location)\b"), "Current location"))
_KINDS = {"input_text": "text", "textarea": "text", "multi_value_single_select": "choice",
          "multi_value_multi_select": "multi"}


# The Education block (a job with "education": "education_required"): its fields are not in the question list, its
# choices come from Greenhouse's own lists. The owner's answer in that list's words is kept apart from the general one,
# so an answer for Greenhouse never changes what Workday gets.
SCHOOL = "School (as Greenhouse lists it)"
DEGREE = "Degree (as Greenhouse lists it)"
DISCIPLINE = "Discipline (as Greenhouse lists it)"
SCHOOL_SOURCES = (SCHOOL, "Education \u2014 School or University", "School or University", "School")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
YES_NO = ("Yes", "No")


@dataclass(frozen=True)
class EducationLists:
    """Greenhouse's own names: `schools` are the hits for the owner's saved school."""
    schools: tuple[str, ...]
    degrees: tuple[str, ...]
    disciplines: tuple[str, ...]


def saved_school(bank: AnswerBank) -> str:
    """The owner's school as saved ("" when none is)."""
    for label in SCHOOL_SOURCES:
        e = bank.match_exact(Question(label))
        if e is not None and e.answer.strip():
            return e.answer.strip()
    return ""


def _bare(school: str) -> str:
    """A listed school without its short form: "Indian Institute of Technology Delhi (IITD)"."""
    return norm(re.sub(r"\s*\([^)]*\)\s*$", "", school))


@dataclass(frozen=True)
class Fill:
    field_id: str
    kind: FillKind
    value: str | tuple[str, ...]
    label: str = ""


@dataclass(frozen=True)
class Plan:
    fills: tuple[Fill, ...]
    unknown: tuple[Question, ...]
    blocker: str | None
    used_entry_ids: tuple[int, ...] = field(default=())


class _Planner:
    def __init__(self, bank: AnswerBank) -> None:
        self.bank = bank
        self.fills: list[Fill] = []
        self.unknown: list[Question] = []
        self.used: list[int] = []
        self.blocker: str | None = None

    def lookup(self, q: Question, *also: str, exact_only: bool = False):
        for text in (q.text, *also):
            ask = Question(text, q.kind, q.options)
            # An exact label/alias hit also counts (one-word questions like "Country" never match fuzzily).
            got = self.bank.resolve(ask, exact_only=exact_only) or self.bank.resolve(ask, exact_only=True)
            if got is not None:
                self.used.append(got.entry_id)
                return got.value
        return None

    def phone_country(self) -> str | None:
        """The phone picker's country: the bank's "Country" answer as written (it may be saved as a choice,
        and the picker's options aren't in the API), else "Country phone code" without its "(+91)"."""
        found = self.lookup(Question("Country"))
        if found:
            return found
        for label in ("Country", "Country phone code"):
            e = self.bank.match_exact(Question(label))
            answer = re.sub(r"\s*\(.*$", "", e.answer).strip() if e is not None and e.answer else ""
            if answer:
                self.used.append(e.id)
                return answer
        return None

    def ask(self, field_id: str, kind: FillKind, q: Question, required: bool, *also: str,
            exact_only: bool = False) -> None:
        value = self.lookup(q, *also, exact_only=exact_only)
        if value is not None:
            self.fills.append(Fill(field_id, kind, value, q.text))
        elif required:
            self.unknown.append(q)

    def question(self, item: dict, resume: Path, email: str, location: bool = False) -> None:
        label = (item.get("label") or "").strip()
        required = bool(item.get("required"))
        fields = item.get("fields") or []
        names = {f.get("name") for f in fields}
        if "cover_letter" in names or "cover_letter_text" in names:
            if required and self.blocker is None:
                self.blocker = COVER_LETTER_REQUIRED
            return
        if "resume" in names:
            self.fills.append(Fill("resume", "file", str(resume), label))
            return
        for f in fields:
            name, ftype = f.get("name") or "", f.get("type") or ""
            if not name or name in _SKIP or ftype == "input_hidden":
                continue
            if name == "email":
                self.fills.append(Fill("email", "text", email, label))
            elif name in _STANDARD:
                self.ask(name, "text", Question(label), required, _STANDARD[name])
                if name == "phone":  # the phone's country picker (not in the API's list)
                    country = self.phone_country()
                    if country:
                        self.fills.append(Fill("country", "choice", country, "Country"))
                    else:  # ask now: a missing country only shows up as an error after Submit
                        self.unknown.append(Question("Country"))
            elif ftype == "input_file":
                if required and self.blocker is None:
                    self.blocker = f"Greenhouse asks for a file upload: {label}"
            elif ftype in _KINDS:
                options = tuple(str(v.get("label") or "").strip() for v in f.get("values") or [])
                kind = _KINDS[ftype]
                q = Question(label, kind, options)
                also = [canon for pattern, canon in _ALIASES if kind == "text" and pattern.search(norm(label))]
                self.ask(name, "location" if location else kind, q, required, *also)

    def _saved(self, *labels: str) -> str | None:
        for label in labels:
            e = self.bank.match_exact(Question(label))
            if e is not None and e.answer.strip():
                self.used.append(e.id)
                return e.answer.strip()
        return None

    def education(self, lists: EducationLists) -> None:
        school = saved_school(self.bank)
        listed = next((s for s in lists.schools if school and norm(school) in (norm(s), _bare(s))), None)
        if listed:  # only the same name: a near one is another school
            self._saved(*SCHOOL_SOURCES)
            self.fills.append(Fill("school--0", "choice", listed, "School"))
        else:
            self.unknown.append(Question(SCHOOL, "choice", tuple(dict.fromkeys((*lists.schools, "Other")))))
        self.ask("degree--0", "choice", Question(DEGREE, "choice", lists.degrees), True, "Degree", exact_only=True)
        self.ask("discipline--0", "choice", Question(DISCIPLINE, "choice", lists.disciplines), True,
                 "Field of study", exact_only=True)
        for field_id, label, workday in (("start-year--0", "Education \u2014 Start year", "Education \u2014 From"),
                                         ("end-year--0", "Education \u2014 End year", "Education \u2014 To")):
            year = re.search(r"\b(?:19|20)\d\d\b", self._saved(label, workday) or "")
            if year:
                self.fills.append(Fill(field_id, "text", year.group(), label))
            else:
                self.unknown.append(Question(label, "date", ("year",)))
        self.ask("end-month--0", "choice", Question("Education \u2014 End month", "choice", MONTHS), True, exact_only=True)

    def survey_consent(self, company: str) -> None:
        """The box a form with a voluntary survey requires: ticked only on the owner's own Yes for this company."""
        text = (f"{company} \u2014 I consent to {company} collecting, storing, and processing my responses to the "
                "demographic data surveys")
        answer = self.lookup(Question(text, "choice", YES_NO), exact_only=True)
        if answer is None:
            self.unknown.append(Question(text, "choice", YES_NO))
        elif answer == "Yes":
            self.fills.append(Fill("gdpr_demographic_data_consent_given_1", "check", "Yes", "Survey consent"))
        elif self.blocker is None:
            self.blocker = f"{company} requires consent to its survey data, and your saved answer is No"

    def demographic(self, item: dict) -> None:
        options = tuple(str(o.get("label") or "").strip() for o in item.get("answer_options") or [])
        kind = "multi" if item.get("type") == "multi_value_multi_select" else "choice"
        q = Question((item.get("label") or "").strip(), kind, options)
        # Voluntary self-identification: only an answer the owner saved for exactly this question.
        self.ask(f"demographic_{item.get('id')}", kind, q, bool(item.get("required")), exact_only=True)


def plan_answers(questions_json: dict, bank: AnswerBank, resume: Path, email: str,
                 education: EducationLists | None = None) -> Plan:
    p = _Planner(bank)
    for item in questions_json.get("questions") or []:
        p.question(item, resume, email)
    for item in questions_json.get("location_questions") or []:
        p.question(item, resume, email, location=True)
    for section in questions_json.get("compliance") or []:
        for item in section.get("questions") or []:
            p.question(item, resume, email)
    for item in (questions_json.get("demographic_questions") or {}).get("questions") or []:
        p.demographic(item)
    if education is not None:
        p.education(education)
    if questions_json.get("demographic_questions") and any(
            c.get("demographic_data_consent_applies") for c in questions_json.get("data_compliance") or []):
        p.survey_consent((questions_json.get("company_name") or "This company").strip())
    return Plan(tuple(p.fills), tuple(p.unknown), p.blocker, tuple(dict.fromkeys(p.used)))

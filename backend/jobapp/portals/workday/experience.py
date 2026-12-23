"""My Experience against the owner's saved work and education.

Workday fills My Experience from its own reading of the resume. Here each of its entries is matched to one saved
job or school, and every field of a matched entry gets a wanted value. An entry that could be more than one saved
item is asked, never guessed. Entries are only corrected: none is added or deleted."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from rapidfuzz import fuzz

from jobapp.answers import AnswerBank, Question, norm
from jobapp.history import Education, Work

LEAVE = "None of these, leave it as it is"
CLOSE = 85  # two spellings of one company, title or school
SURE = 5  # a company or school, or a title or degree with a date; never a common title alone
FIELDS = {  # section → Workday's field key or label (normalised) → the saved item's attribute
    "workExperience": {
        "jobTitle": "title", "companyName": "company", "location": "location", "startDate": "start", "endDate": "end",
        "currentlyWorkHere": "current", "roleDescription": "description",
        "job title": "title", "company": "company", "from": "start", "to": "end", "i currently work here": "current",
        "role description": "description"},
    "education": {
        "schoolName": "school", "school": "school", "degree": "degree", "fieldOfStudy": "field", "gradeAverage": "grade",
        "firstYearAttended": "start", "lastYearAttended": "end",
        "school or university": "school", "field of study": "field", "overall result gpa": "grade", "from": "start",
        "to": "end", "to actual or expected": "end"},
}
NAMES = {"workExperience": "Work Experience", "education": "Education"}


@dataclass(frozen=True)
class Wanted:
    attr: str
    value: str | bool
    question: str  # what the owner is asked when Workday does not take the value; the answer then wins
    item: Work | Education


@dataclass
class Match:
    wanted: dict[str, Wanted] = field(default_factory=dict)  # automation id → value
    asks: list[tuple[int, Question]] = field(default_factory=list)  # (field index, which saved item is this?)
    current: set[str] = field(default_factory=set)  # entries ("workExperience-185") of the owner's current job


def _split(automation_id: str) -> tuple[str, str, str] | None:
    """("workExperience", "workExperience-185", "jobTitle") for a repeating entry's field."""
    m = re.fullmatch(r"((workExperience|education)-\d+)--(.+)", automation_id)
    return (m.group(2), m.group(1), m.group(3)) if m else None


def attribute(section: str, key: str, label: str) -> str | None:
    return FIELDS[section].get(key) or FIELDS[section].get(norm(label))


def same_text(a: str, b: str) -> bool:
    return norm(a) == norm(b)


def _close(a: str, b: str) -> bool:
    a, b = norm(a), norm(b)
    return bool(a and b) and (a == b or (min(len(a), len(b)) > 3 and fuzz.token_set_ratio(a, b) >= CLOSE))


def _month_of(value: str) -> str:
    """The widget's "7/2021", "1/7/2021" or "2021" as "2021-07" or "2021"."""
    parts = [p for p in re.split(r"\D+", value) if p]
    if not parts or len(parts[-1]) != 4:
        return ""
    return f"{parts[-1]}-{int(parts[-2]):02d}" if len(parts) > 1 else parts[-1]


def _score(section: str, got: dict[str, str], item) -> int:
    """How much an entry looks like a saved item. Names count most; a date alone is weak evidence."""
    if section == "workExperience":
        # Workday often swaps the title and the company, or puts both in one box.
        names = 3 * (_close(got.get("company", ""), item.company) or _close(got.get("title", ""), item.company)) \
            + 2 * (_close(got.get("title", ""), item.title) or _close(got.get("company", ""), item.title))
    else:
        names = 3 * _close(got.get("school", ""), item.school) + 2 * _close(got.get("degree", ""), item.degree) \
            + _close(got.get("field", ""), item.field)
    dates = sum(1 for a in ("start", "end") if getattr(item, a) and _month_of(got.get(a, "")) == getattr(item, a))
    return 2 * names + dates


def match(step, bank: AnswerBank) -> Match:
    out = Match()
    entries: dict[str, dict] = {}
    for i, f in enumerate(step.fields):
        if (parts := _split(f.automation_id)) and (attr := attribute(parts[0], parts[2], f.label)):
            e = entries.setdefault(parts[1], {"section": parts[0], "prefix": parts[1], "first": i, "fields": []})
            e["fields"].append((f, attr))
    for section in FIELDS:
        items = list(bank.history.work if section == "workExperience" else bank.history.education)
        mine = [e for e in entries.values() if e["section"] == section]
        if items and mine:
            _assign(section, mine, items, bank, out)
    return out


def _assign(section: str, entries: list[dict], items: list, bank: AnswerBank, out: Match) -> None:
    free = list(range(len(items)))
    left = []
    for e in entries:
        e["got"] = {a: f.value.strip() for f, a in e["fields"] if f.value.strip() and a != "current"}
        e["question"] = _which(section, e, items)
        said = bank.match_exact(Question(e["question"]))
        if said is not None and same_text(said.answer, LEAVE):
            continue
        pick = next((i for i in free if said is not None and same_text(items[i].label, said.answer)), None)
        if pick is None:
            left.append(e)
        else:
            free.remove(pick)
            _want(section, e, items[pick], out)
    # Strongest evidence first, and only when it points at one saved item and at one entry.
    while left and free:
        ranked = sorted(((_score(section, e["got"], items[i]), n, i) for n, e in enumerate(left) for i in free), reverse=True)
        best = ranked[0]
        rival = any(s == best[0] and (n == best[1]) != (i == best[2]) for s, n, i in ranked[1:])
        if best[0] < SURE or rival:
            break
        free.remove(best[2])
        _want(section, left.pop(best[1]), items[best[2]], out)
    if len(entries) == len(items) and len(left) == len(free) == 1:  # one each remains: they belong together
        _want(section, left.pop(), items[free.pop()], out)
    for e in left:
        if not e["got"] and free:  # an empty entry takes the next saved item, in the owner's order
            _want(section, e, items[free.pop(0)], out)
        elif free:
            out.asks.append((e["first"], Question(e["question"], "choice", (*(items[i].label for i in free), LEAVE))))


def _which(section: str, e: dict, items: list) -> str:
    keys = ("title", "company", "start") if section == "workExperience" else ("degree", "school", "end")
    shown = ", ".join(e["got"][k] for k in keys if e["got"].get(k)) or "an entry without a name"
    return f"Which of your saved {'jobs' if section == 'workExperience' else 'schools'} is Workday's “{shown[:150]}”?"


def _want(section: str, e: dict, item, out: Match) -> None:
    if getattr(item, "current", False):
        out.current.add(e["prefix"])
    for f, attr in e["fields"]:
        value = getattr(item, attr)
        if attr == "end" and getattr(item, "current", False):
            continue  # a current job has no end: form.py's own rule for To
        out.wanted[f.automation_id] = Wanted(attr, value, f"{NAMES[section]} — {f.label} for {item.label}", item)

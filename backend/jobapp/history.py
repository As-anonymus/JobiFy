"""My work and education: the owner's jobs and schools, entered (or checked) once by them. The Workday robot
compares My Experience with it, because Workday's own reading of a resume is often wrong or leaves gaps."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, fields

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .models import HistoryEntry


@dataclass(frozen=True)
class Work:
    title: str = ""
    company: str = ""
    location: str = ""
    start: str = ""  # YYYY-MM
    end: str = ""  # YYYY-MM, "" while current
    current: bool = False
    description: str = ""

    @property
    def label(self) -> str:
        return ", ".join(p for p in (self.title, self.company) if p) + (f" ({self.start})" if self.start else "")


@dataclass(frozen=True)
class Education:
    school: str = ""
    degree: str = ""
    field: str = ""
    start: str = ""  # YYYY
    end: str = ""  # YYYY
    grade: str = ""

    @property
    def label(self) -> str:
        return ", ".join(p for p in (self.degree, self.school) if p) + (f" ({self.end})" if self.end else "")


@dataclass(frozen=True)
class History:
    work: tuple[Work, ...] = ()
    education: tuple[Education, ...] = ()


_KINDS = {"work": Work, "education": Education}


def _build(kind: str, data: dict):
    cls = _KINDS[kind]
    names = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in (data or {}).items() if k in names})


def load(session: Session) -> History:
    out: dict[str, list] = {k: [] for k in _KINDS}
    for row in session.scalars(select(HistoryEntry).order_by(HistoryEntry.position, HistoryEntry.id)):
        if row.kind in out:
            out[row.kind].append(_build(row.kind, row.data))
    return History(tuple(out["work"]), tuple(out["education"]))


def save(session: Session, history: History) -> None:
    """Replace the whole list. The caller commits."""
    session.execute(delete(HistoryEntry))
    for kind, items in (("work", history.work), ("education", history.education)):
        for i, item in enumerate(items):
            session.add(HistoryEntry(kind=kind, position=i, data=asdict(item)))
    session.flush()


# --- Suggestions: plain text rules over the resume's own lines (no AI). The owner checks them before saving. ---

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_POINT = r"(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?[\s,'’]*\d{4}|\d{1,2}\s*[/.-]\s*\d{4}|\d{4})"
_NOW = r"(?:present|current|now|till date|to date|ongoing)"
_RANGE = re.compile(rf"\(?\b({_POINT})\s*(?:-|–|—|to|until)\s*({_POINT}|{_NOW})\b\)?", re.I)
_SINGLE_YEAR = re.compile(r"\(?\b((?:19|20)\d{2})\b\)?")
_SPLIT = re.compile(r"\s*(?:\||•|·|\t|\s[-–—]\s|,|\bat\b|@)\s*", re.I)
_DEGREE = re.compile(
    r"\b(b\.?\s?tech|b\.?\s?e\b|b\.?\s?sc|b\.?\s?com|b\.?\s?c\.?a|b\.?\s?b\.?a|b\.?\s?a\b|m\.?\s?tech|m\.?\s?sc|m\.?\s?c\.?a|m\.?\s?b\.?a|m\.?\s?s\b"
    r"|m\.?\s?a\b|m\.?\s?e\b|ph\.?\s?d|bachelor\w*(?: of [a-z]+)?|master\w*(?: of [a-z]+)?|doctorate|diploma|associate\w*)\.?", re.I)
_SCHOOL = re.compile(r"\b(university|institute|college|school|academy|iit|nit|iiit|polytechnic|vidyalaya)\b", re.I)
_GRADE = re.compile(r"\b(?:c?gpa|cpi|grade|percentage|marks)\b\s*[:\-–]?\s*(\d[\d.]*\s*%?(?:\s*/\s*\d+)?)", re.I)
_MAX_DESCRIPTION = 1500


def _month(point: str) -> str:
    """ "Jul 2021", "07/2021" or "2021" as YYYY-MM or YYYY; "" for "Present"."""
    y = re.search(r"\d{4}", point)
    if y is None:
        return ""
    if m := re.match(r"[a-z]{3}", point.strip().lower()):
        return f"{y.group(0)}-{_MONTHS.index(m.group(0)) + 1:02d}"
    if m := re.match(r"(\d{1,2})\s*[/.-]\s*\d{4}", point.strip()):
        return f"{y.group(0)}-{int(m.group(1)):02d}" if 1 <= int(m.group(1)) <= 12 else y.group(0)
    return y.group(0)


def _entries(body: list[str]) -> list[tuple[list[str], str, str, bool, list[str]]]:
    """(heading lines, start, end, current, what was done) for each line with a date range in a section."""
    from .ats import BULLET

    out: list[tuple[list[str], str, str, bool, list[str]]] = []
    loose: list[str] = []  # lines since the last dated one: its description, or the next entry's heading
    for line in body:
        if m := _RANGE.search(line):
            rest = (line[:m.start()] + " " + line[m.end():]).strip(" ,|-–—()")
            head = [rest] if len(rest) > 3 else [loose.pop()] if loose else []
            if out:
                out[-1][4].extend(_sentences(loose))
            end = _month(m.group(2))
            out.append((head, _month(m.group(1)), end, not end, []))
            loose = []
        else:
            loose.append(line)
    if out:
        out[-1][4].extend(_sentences(loose))
    return [(h, a, b, c, [BULLET.sub("", x, count=1).strip() for x in d]) for h, a, b, c, d in out]


def _sentences(lines: list[str]) -> list[str]:
    """The lines with the page's own line breaks undone: a line goes on when the next starts in lower case."""
    out: list[str] = []
    for line in (x.strip() for x in lines):
        if out and line[:1].islower():
            out[-1] += " " + line
        elif line:
            out.append(line)
    return out


def suggest(text: str) -> History:
    from .ats import _lines, _sections

    work, education = [], []
    for title, body in _sections(_lines(text)):
        if title == "Experience":
            for head, start, end, current, bullets in _entries(body):
                parts = [p for p in _SPLIT.split(" | ".join(head)) if p]
                if parts:
                    work.append(Work(parts[0], parts[1] if len(parts) > 1 else "", ", ".join(parts[2:4]),
                                     start if len(start) == 7 else "", end if len(end) == 7 else "", current,
                                     "\n".join(bullets)[:_MAX_DESCRIPTION]))
        elif title == "Education":
            for item in _schools(body):
                education.append(item)
    return History(tuple(work), tuple(education))


def _schools(body: list[str]) -> list[Education]:
    """One entry per line (or neighbouring lines) naming a degree and a school."""
    out: list[dict] = []
    for line in body:
        found: dict[str, str] = {}
        years = _RANGE.search(line)
        if years:
            found["start"], found["end"] = _month(years.group(1))[:4], _month(years.group(2))[:4]
            line = line[:years.start()] + line[years.end():]
        elif y := _SINGLE_YEAR.search(line):
            found["end"] = y.group(1)
            line = line[:y.start()] + line[y.end():]
        for part in (p.strip(" ()") for p in _SPLIT.split(line)):
            if m := _DEGREE.match(part):
                found.setdefault("degree", m.group(0).strip())
                field = re.sub(r"^\s*(?:in|of|\(|-|–|:)\s*", "", part[m.end():]).strip(" ()")
                if field:
                    found.setdefault("field", field)
            elif _SCHOOL.search(part):
                found.setdefault("school", part)
            elif g := _GRADE.search(part):
                found.setdefault("grade", g.group(1).strip())
            elif "degree" in found and "school" not in found and len(part) > 3 and not re.search(r"\d", part):
                found.setdefault("field", part)  # "B.Tech, Computer Science — Example University"
        if not found:
            continue
        if out and not (found.keys() & out[-1].keys()):
            out[-1].update(found)
        else:
            out.append(found)
    return [Education(**e) for e in out if e.get("school") or e.get("degree")]

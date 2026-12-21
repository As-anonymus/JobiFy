"""Resume check: a rule-based ATS-readiness score (no AI), keyword coverage against a job, and what was read.

There is no official ATS score; this estimates what parsers and keyword filters look at: readable text, contact
details, standard headings, dates, results with numbers, length and a parser-safe layout. Same input, same score."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Literal

from jobapp.fit import _named, job_skills
from jobapp.skills import display_name, skills_in

Status = Literal["pass", "warn", "fail"]


@dataclass
class Check:
    key: str
    label: str
    status: Status
    points: int
    max_points: int
    fix: str | None = None


@dataclass
class PastedJob:
    """A job description pasted by the owner, shaped like a Job for `fit.job_skills`."""
    title: str
    description: str
    skills: list[str] = field(default_factory=list)


EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE = re.compile(r"(?<!\d)(?:\+?\d[\d ()-]{8,}\d)(?!\d)")
LINKEDIN = re.compile(r"linkedin\.com/", re.I)
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_POINT = rf"(?:{_MONTH}\s*'?\d{{2,4}}|\d{{1,2}}/\d{{2,4}}|\d{{4}})"
DATE_RANGE = re.compile(rf"(?<!\d){_POINT}\s*(?:-|–|—|to)\s*(?:{_POINT}(?!\d)|present|current|now|till date|today)", re.I)
BULLET = re.compile(r"^\s*[•●▪◦‣∙·*–-]\s+")
NUMBER = re.compile(r"\d")

HEADINGS: dict[str, tuple[str, ...]] = {
    "Summary": ("summary", "profile", "professional summary", "about me", "objective", "career objective"),
    "Experience": ("experience", "work experience", "professional experience", "work history", "employment",
                   "employment history", "career history", "internships", "internship", "internship experience"),
    "Education": ("education", "academic background", "qualifications", "academics", "education and training"),
    "Skills": ("skills", "technical skills", "key skills", "core skills", "core competencies", "competencies",
               "technologies", "tools", "skills and tools"),
    "Projects": ("projects", "key projects", "personal projects"),
    "Certifications": ("certifications", "certificates", "licenses", "licenses and certifications"),
    "Achievements": ("achievements", "awards", "honours", "honors", "awards and achievements"),
    "Publications": ("publications", "papers"),
    "Languages": ("languages",),
}
REQUIRED = ("Experience", "Education", "Skills")
_HEADING_OF = {name: title for title, names in HEADINGS.items() for name in names}


def _lines(text: str) -> list[str]:
    return [line.strip() for line in (text or "").splitlines() if line.strip()]


def _words(text: str) -> int:
    return len(re.findall(r"\w+", text or ""))


def heading_of(line: str) -> str | None:
    """The standard section a line heads ("Experience" for "WORK HISTORY:"), or None."""
    key = re.sub(r"[^a-z& ]", "", line.lower().replace("&", "and")).strip()
    key = re.sub(r"\s+", " ", key)
    if len(key.split()) > 4:
        return None
    if key in _HEADING_OF:
        return _HEADING_OF[key]
    head = key.split(" and ")[0].strip()  # "Skills & Interests", "Education & Certifications"
    return _HEADING_OF.get(head)


def phone_in(text: str) -> bool:
    """A phone number: at least 10 digits, and not a year range like "2019 - 2021"."""
    for m in PHONE.finditer(text):
        if re.fullmatch(r"\d{4}\s*[-–—]\s*\d{4}", m.group(0).strip()):
            continue
        if len(re.sub(r"\D", "", m.group(0))) >= 10:
            return True
    return False


def _sections(lines: list[str]) -> list[tuple[str, list[str]]]:
    out: list[tuple[str, list[str]]] = []
    for line in lines:
        title = heading_of(line)
        if title is not None:
            out.append((title, []))
        elif out:
            out[-1][1].append(line)
    return out


def _bullets(lines: list[str], sections: list[tuple[str, list[str]]]) -> list[str]:
    marked = [line for line in lines if BULLET.match(line)]
    if marked:
        return marked
    # No bullet symbols survived (common in PDF text): rebuild bullets from wrapped lines. A line that starts with a
    # capital letter starts a new bullet; one that starts lower-case (or with a digit) continues the previous one.
    chunks: list[str] = []
    for title, body in sections:
        if title not in ("Experience", "Projects"):
            continue
        for line in body:
            if DATE_RANGE.search(line):
                chunks.append("")
            elif chunks and chunks[-1] and not line[0].isupper():
                chunks[-1] += " " + line
            else:
                chunks.append(line)
    return [c for c in chunks if _words(c) >= 8]


def _check(key: str, label: str, max_points: int, points: int, fix: str | None, warn_below: int | None = None) -> Check:
    if points >= max_points:
        return Check(key, label, "pass", max_points, max_points, None)
    status: Status = "fail" if points == 0 or (warn_below is not None and points < warn_below) else "warn"
    return Check(key, label, status, points, max_points, fix)


def checks(text: str, pages: int) -> list[Check]:
    """The seven checks in display order; their points add up to the format score (max 100)."""
    lines = _lines(text)
    words = _words(text)
    out: list[Check] = []

    if words >= 150:
        out.append(_check("readable", "Text is readable", 20, 20, None))
    else:
        out.append(_check("readable", "Text is readable", 20, 10 if words >= 50 else 0,
                          "Little text could be read: save the resume as a text PDF (export from Word or Google Docs), "
                          "not a scan or an image."))
    if words < 50:  # nothing else can be judged from a scan
        for key, label, mx in (("contact", "Contact details", 15), ("headings", "Standard headings", 20),
                               ("dates", "Dates on roles", 10), ("numbers", "Results with numbers", 15),
                               ("length", "Length", 10), ("layout", "Parser-safe layout", 10)):
            out.append(Check(key, label, "fail", 0, mx, "Fix the readable text first."))
        return out

    has_email, has_phone, has_li = bool(EMAIL.search(text)), phone_in(text), bool(LINKEDIN.search(text))
    missing = [n for n, ok in (("email", has_email), ("phone number", has_phone)) if not ok]
    if missing:
        out.append(Check("contact", "Contact details", "fail", 8 * has_email + 5 * has_phone + 2 * has_li, 15,
                         f"Add your {' and '.join(missing)} near the top, as plain text."))
    else:
        out.append(_check("contact", "Contact details", 15, 13 + 2 * has_li,
                          "Add your LinkedIn profile URL next to your email and phone."))

    sections = _sections(lines)
    found = {title for title, _ in sections}
    lacking = [t for t in REQUIRED if t not in found]
    out.append(_check("headings", "Standard headings", 20, round(20 * (3 - len(lacking)) / 3),
                      f"Use standard headings parsers look for: add {', '.join(lacking)}." if lacking else None,
                      warn_below=14))

    ranges = DATE_RANGE.findall(text)
    if ranges:
        out.append(_check("dates", "Dates on roles", 10, 10, None))
    else:
        out.append(Check("dates", "Dates on roles", "fail", 0, 10,
                         "Give every role a date range, like \"Jan 2021 – Present\"."))

    bullets = _bullets(lines, sections)
    share = sum(1 for b in bullets if NUMBER.search(b)) / len(bullets) if bullets else 0.0
    fix_numbers = "Add results with numbers to more bullets (%, time saved, size of team, users, money)."
    if not bullets:
        out.append(Check("numbers", "Results with numbers", "warn", 5, 15,
                         "Describe each role in bullet points that start with what you did and end with a result."))
    else:
        points = 15 if share >= 0.4 else 8 if share >= 0.2 else 3
        out.append(_check("numbers", "Results with numbers", 15, points, fix_numbers, warn_below=4))

    if pages > 2:
        out.append(Check("length", "Length", "fail", 0, 10, f"{pages} pages is long: keep it to one or two."))
    elif 350 <= words <= 900:
        out.append(_check("length", "Length", 10, 10, None))
    else:
        fix = ("Short: add detail on what you did and achieved (aim for 350–900 words)." if words < 350
               else "Long: cut older or less relevant bullets (aim for 350–900 words).")
        out.append(Check("length", "Length", "warn", 5, 10, fix))

    short = sum(1 for line in lines if _words(line) <= 3) / len(lines)
    fix_layout = ("The text reads as many short fragments, a sign of columns, tables or text boxes. "
                  "Use one column with plain text sections.")
    out.append(_check("layout", "Parser-safe layout", 10, 10 if short <= 0.3 else 5 if short <= 0.5 else 0, fix_layout))
    return out


def coverage(job, text: str) -> tuple[int | None, list[str], list[str]]:
    """(percent of the job's skills the resume names, matched, missing); (None, [], []) when the job names none."""
    skills = job_skills(job)
    if not skills:
        return None, [], []
    groups = set(skills_in(text))
    matched, missing = [], []
    for s in skills:
        hit = s.group in groups if s.group is not None else any(_named(text, n) for n in s.names)
        (matched if hit else missing).append(s.name)
    return round(100 * len(matched) / len(skills)), matched, missing


def score(text: str, pages: int, job=None) -> dict:
    found = checks(text, pages)
    format_score = sum(c.points for c in found)
    pct, matched, missing = coverage(job, text) if job is not None else (None, [], [])
    total = format_score if pct is None else round(0.6 * pct + 0.4 * format_score)
    return {"score": total, "format_score": format_score, "coverage": pct, "checks": [asdict(c) for c in found],
            "matched": matched, "missing": missing}


def extracted(text: str, pages: int, doc=None) -> dict:
    """What was read from the resume: name, contact lines, sections with items, skills, size and the raw text."""
    lines = _lines(text)
    if doc is not None:
        name, contact = doc.name, list(doc.contact)
        sections = [{"title": s.title, "items": [{"heading": i.heading, "dates": i.dates, "bullets": len(i.bullets)}
                                                for i in s.items]} for s in doc.sections]
    else:
        name = lines[0] if lines else ""
        contact = [line for line in lines[:6] if EMAIL.search(line) or PHONE.search(line) or "http" in line
                   or LINKEDIN.search(line)]
        sections = []
        for title, body in _sections(lines):
            items: list[dict] = []
            for line in body:
                m = DATE_RANGE.search(line)
                if m:
                    heading = (line[:m.start()] + line[m.end():]).strip(" ,|-–—")
                    items.append({"heading": heading, "dates": m.group(0), "bullets": 0})
                elif items and BULLET.match(line):
                    items[-1]["bullets"] += 1
            sections.append({"title": title, "items": items})
    return {"name": name, "contact": contact, "sections": sections,
            "skills": [display_name(i) for i in skills_in(text)], "words": _words(text), "pages": pages,
            "raw_text": text}

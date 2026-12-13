"""How well the resume covers a job's skills: no AI, a word comparison. Shown in Review; never filters.

A job's skills are its listed skills (Naukri sends them) plus the built-in vocabulary skills its title
and description name. A skill is covered when the resume text names it by any of its names."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from jobapp.skills import display_name, group_of, names_of, skills_in

MAX_MISSING = 6


@dataclass(frozen=True)
class Skill:
    name: str
    names: tuple[str, ...]


def job_skills(job) -> list[Skill]:
    out: dict[object, Skill] = {}
    for raw in job.skills or []:
        raw = str(raw).strip()
        if not raw:
            continue
        i = group_of(raw)
        if i is None:
            out.setdefault(raw.lower(), Skill(raw, (raw,)))
        else:
            out.setdefault(i, Skill(display_name(i), names_of(i)))
    for i in skills_in(f"{job.title}\n{job.description or ''}"):
        out.setdefault(i, Skill(display_name(i), names_of(i)))
    return list(out.values())


def _named(text: str, name: str) -> bool:
    return re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text, re.I) is not None


def fit_for(job, resume_text: str) -> tuple[int | None, list[str]]:
    """(percent of the job's skills the resume names, up to six it doesn't); (None, []) without both."""
    skills = job_skills(job)
    if not resume_text.strip() or not skills:
        return None, []
    missing = [s.name for s in skills if not any(_named(resume_text, n) for n in s.names)]
    return round(100 * (len(skills) - len(missing)) / len(skills)), missing[:MAX_MISSING]


_cache: dict[str, tuple[float, str]] = {}


def resume_text(path: Path | None) -> str:
    """The PDF's text, read once per file version; "" when there is no readable resume."""
    if path is None or not path.is_file():
        return ""
    key, mtime = str(path), path.stat().st_mtime
    hit = _cache.get(key)
    if hit and hit[0] == mtime:
        return hit[1]
    from jobapp.tailor import extract_text

    try:
        text = extract_text(path)
    except Exception:
        text = ""
    _cache[key] = (mtime, text)
    return text


def default_resume_text(session) -> str:
    from jobapp.config import get_settings
    from jobapp.resume_versions import resume_for

    try:
        settings = get_settings()
        if not settings.resume_path:
            return ""
        return resume_text(resume_for(session, None, settings))
    except Exception:  # no settings (tests) or an unreadable resume: no fit shown
        return ""

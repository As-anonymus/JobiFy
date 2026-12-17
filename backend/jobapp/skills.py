"""Built-in skill vocabulary (skills.json): groups of names for one skill. The first name is the one shown.
Used to match a profile keyword against its other names, and to read a job's skills from its text."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def _groups() -> tuple[tuple[str, ...], ...]:
    raw = json.loads((Path(__file__).with_name("skills.json")).read_text(encoding="utf-8"))
    return tuple(tuple(n.strip() for n in g if n.strip()) for g in raw)


@lru_cache(maxsize=1)
def _index() -> dict[str, int]:
    return {n.lower(): i for i, g in enumerate(_groups()) for n in g}


def group_of(name: str) -> int | None:
    return _index().get(name.strip().lower())


def skill_names(keyword: str) -> tuple[str, ...]:
    """Every name of the keyword's skill (lower case), or just the keyword when it is not in the list."""
    i = group_of(keyword)
    return (keyword,) if i is None else tuple(n.lower() for n in _groups()[i])


def display_name(i: int) -> str:
    return _groups()[i][0]


def names_of(i: int) -> tuple[str, ...]:
    return _groups()[i]


@lru_cache(maxsize=1)
def _vocab_re() -> re.Pattern:
    names = sorted(_index(), key=len, reverse=True)
    return re.compile(r"(?<!\w)(?:" + "|".join(re.escape(n) for n in names) + r")(?!\w)", re.I)


def skills_in(text: str) -> list[int]:
    """Groups of the vocabulary skills named in the text, in order of first mention."""
    seen: dict[int, None] = {}
    for m in _vocab_re().finditer(text or ""):
        i = _index().get(m.group(0).lower())
        if i is not None:
            seen.setdefault(i, None)
    return list(seen)

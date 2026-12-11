"""Company identity, ratings and tags.

A company is known by a key: the id of its entry in company_tags.json when the name matches one
(so "Accenture in India" and "Accenture" share a rating and tags), else its normalized name.
Ratings come only from what a portal already sends with its jobs (Naukri's AmbitionBox data);
auto tags come from the bundled list; the owner adds tags and hides auto tags per company.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from jobapp.models import Company

_LEGAL = {"pvt", "private", "ltd", "limited", "inc", "llp", "llc", "corp", "corporation", "co", "plc",
          "gmbh", "ag", "bv", "sa"}
# Aliases that are ordinary words: they match only the whole name, never "<alias> something".
_EXACT_ONLY = {"target", "shell", "apple", "meta", "slice", "visa", "empower", "luminous", "reliance",
               "citi", "axa", "tvh", "amex", "niq", "p g"}

MAX_OWN_TAGS = 8
MAX_TAG_LEN = 24


def normalize(name: str) -> str:
    words = re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).split()
    while len(words) > 1 and words[-1] in _LEGAL:
        words.pop()
    return " ".join(words)


@lru_cache(maxsize=1)
def _catalog() -> dict[str, dict]:
    data = json.loads((Path(__file__).parent / "company_tags.json").read_text(encoding="utf-8"))
    return data["companies"]


@lru_cache(maxsize=1)
def _aliases() -> list[tuple[str, str]]:
    """(alias, id), longest alias first, so "hcl technologies" wins over a shorter alias."""
    pairs = [(a, cid) for cid, entry in _catalog().items() for a in entry["aliases"]]
    return sorted(pairs, key=lambda p: -len(p[0]))


@lru_cache(maxsize=2048)
def company_key(name: str) -> str:
    norm = normalize(name)
    for alias, cid in _aliases():
        if norm == alias or (alias not in _EXACT_ONLY and norm.startswith(alias + " ")):
            return cid
    return norm


def auto_tags(key: str) -> list[str]:
    entry = _catalog().get(key)
    return list(entry["tags"]) if entry else []


def list_name(key: str) -> str | None:
    entry = _catalog().get(key)
    return entry["name"] if entry else None


def tags_for(key: str, row: Company | None) -> list[str]:
    """Auto tags the owner has not hidden, then the owner's own tags (no duplicates)."""
    removed = {t.lower() for t in (row.removed_tags if row else []) or []}
    out: list[str] = []
    for tag in [*auto_tags(key), *((row.user_tags if row else []) or [])]:
        if tag.lower() not in removed and tag.lower() not in {t.lower() for t in out}:
            out.append(tag)
    return out


def clean_tags(tags: Iterable[str]) -> list[str]:
    out: list[str] = []
    for tag in tags:
        tag = " ".join(str(tag).split())
        if not tag or len(tag) > MAX_TAG_LEN:
            raise ValueError(f"A tag must be 1–{MAX_TAG_LEN} characters")
        if tag.lower() not in {t.lower() for t in out}:
            out.append(tag)
    return out


def note_ratings(session: Session, postings: Iterable, now: datetime) -> int:
    """Store the rating each posting carries on its company's row; returns how many rows changed.
    The caller commits."""
    latest: dict[str, object] = {}
    for p in postings:
        if getattr(p, "rating", None) is not None:
            latest[company_key(p.company)] = p
    if not latest:
        return 0
    rows = {c.key: c for c in session.scalars(select(Company).where(Company.key.in_(latest)))}
    changed = 0
    for key, p in latest.items():
        row = rows.get(key)
        if row is None:
            row = Company(key=key, name=list_name(key) or p.company)
            session.add(row)
        if (row.rating, row.rating_count) != (p.rating, p.rating_count) or row.rating_url != (p.rating_url or row.rating_url):
            changed += 1
        row.rating = p.rating
        row.rating_count = p.rating_count
        row.rating_url = p.rating_url or row.rating_url
        row.rating_at = now
    return changed


def company_summary(session: Session | None, name: str) -> dict:
    """The card's company block. Company rows are read once per session (a request), so a list of
    cards costs one query."""
    key = company_key(name)
    row = None
    if session is not None:
        rows = session.info.get("_company_rows")
        if rows is None:
            rows = session.info["_company_rows"] = {c.key: c for c in session.scalars(select(Company))}
        row = rows.get(key)
    return {"key": key, "rating": row.rating if row else None,
            "rating_count": row.rating_count if row else None, "tags": tags_for(key, row)}

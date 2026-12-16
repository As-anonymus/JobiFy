"""The same job on another site: a new match at the same company whose title is nearly the same, or
whose title and description mean the same (the local embedding model; title only without it). Measured
2026-12-16 over 30 days: true twins scored 0.83 and 0.98, different jobs at the same company at most 0.75.
A twin of a job you already acted on is never auto-applied: it waits in Review with a note."""
from __future__ import annotations

from datetime import datetime, timedelta

import httpx
from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.orm import Session

from .bank_similar import cosine, embed
from .ingest import _norm
from .models import Application, Job

WINDOW = timedelta(days=30)
COMPANY_MIN = 90
TITLE_SAME = 95
MEANING_MIN = 0.80
ACTED = ("queued", "applying", "takeover", "takeover_queued", "applied", "interview", "offer", "rejected")


def _text(title: str, description: str) -> str:
    return f"{title}\n{(description or '')[:1500]}"


async def find_twin(session: Session, portal: str, company: str, title: str, description: str, now: datetime,
                    http: httpx.AsyncClient | None = None) -> Job | None:
    """An already-acted-on job from another site that is this one; None when there is none."""
    key = _norm(company)
    rows = session.scalars(select(Job).join(Application).where(
        Job.portal != portal, Job.first_seen_at > now - WINDOW, Application.status.in_(ACTED))).all()
    same_company = [j for j in rows if key and fuzz.token_set_ratio(key, _norm(j.company)) >= COMPANY_MIN]
    if not same_company:
        return None
    for j in same_company:
        if fuzz.token_sort_ratio(_norm(title), _norm(j.title)) >= TITLE_SAME:  # "AI / ML" = "AI/ML"
            return j
    if not description:
        return None
    texts = [_text(title, description), *(_text(j.title, j.description) for j in same_company if j.description)]
    vectors = await embed(texts, http)
    if vectors is None:
        return None
    best = max(((cosine(vectors[texts[0]], vectors[_text(j.title, j.description)]), j)
                for j in same_company if j.description), default=None, key=lambda t: t[0])
    return best[1] if best and best[0] >= MEANING_MIN else None

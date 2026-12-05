from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .matching import MatchResult, ProfileSpec, evaluate
from urllib.parse import urlparse

from .models import Application, ApplicationEvent, Job, WorkdayCompany
from .portals.base import JobDetail, JobPosting, external_kind
from .portals.workday.urls import parse_careers_url

DEDUPE_WINDOW = timedelta(days=30)
_NOISE = {"pvt", "private", "ltd", "limited", "inc", "llp", "co"}


def _norm(s: str) -> str:
    tokens = re.sub(r"[^a-z0-9]+", " ", s.lower()).split()
    return " ".join(t for t in tokens if t not in _NOISE)


def dedupe_key(company: str, title: str) -> str:
    return f"{_norm(company)}|{_norm(title)}"


_LOCALE = re.compile(r"^[a-z]{2}([-_][A-Za-z]{2})?$")


def normalise_workday_url(url: str | None) -> str | None:
    """scheme+host lowercased, no query/fragment, no leading /<locale>, no trailing slash."""
    parts = urlparse((url or "").strip())
    if not parts.hostname:
        return None
    segments = [s for s in parts.path.split("/") if s]
    if segments and _LOCALE.match(segments[0]):
        segments = segments[1:]
    return f"{parts.scheme.lower()}://{parts.hostname.lower()}/{'/'.join(segments)}".rstrip("/")


def workday_ref(url: str | None) -> tuple[str, str] | None:
    """(tenant, requisition id) of a Workday job URL: .../Title_<reqid>."""
    parts = urlparse((url or "").strip())
    host = (parts.hostname or "").lower()
    last = parts.path.rstrip("/").rsplit("/", 1)[-1]
    if not host.endswith(".myworkdayjobs.com") or "_" not in last:
        return None
    return host.split(".")[0], last.rsplit("_", 1)[1].lower()


def _same_workday_job(url_a: str | None, url_b: str | None) -> bool:
    na, nb = normalise_workday_url(url_a), normalise_workday_url(url_b)
    if na and na == nb:
        return True
    ra, rb = workday_ref(url_a), workday_ref(url_b)
    return ra is not None and ra == rb


def workday_duplicate(session: Session, external_url: str | None) -> bool:
    """A Naukri redirect to a Workday posting that is already stored (watch list or earlier Naukri)."""
    if external_kind(external_url) != "workday":
        return False
    rows = session.execute(select(Job.portal, Job.url, Job.portal_job_id, Job.external_url)
                           .where((Job.portal == "workday") | (Job.external_kind == "workday")))
    ref = workday_ref(external_url)
    for portal, url, portal_job_id, ext in rows:
        if portal == "workday":
            tenant, _, req = portal_job_id.partition(":")
            if _same_workday_job(external_url, url) or (ref is not None and ref == (tenant.lower(), req.lower())):
                return True
        elif _same_workday_job(external_url, ext):
            return True
    return False


def _workday_posting_stored_via_naukri(session: Session, p: JobPosting) -> bool:
    tenant, _, req = p.portal_job_id.partition(":")
    for (ext,) in session.execute(select(Job.external_url).where(Job.external_kind == "workday")):
        if _same_workday_job(p.url, ext) or workday_ref(ext) == (tenant.lower(), req.lower()):
            return True
    return False


def _upsert_workday_company(session: Session, external_url: str, name: str) -> None:
    try:
        site = parse_careers_url(external_url)
    except ValueError:
        return
    exists = session.scalar(select(WorkdayCompany.id).where(WorkdayCompany.host == site.host,
                                                            WorkdayCompany.site == site.site))
    if exists is None:
        session.add(WorkdayCompany(name=name, careers_url=f"https://{site.host}/{site.site}", host=site.host,
                                   tenant=site.tenant, site=site.site, source="naukri", enabled=True))


@dataclass
class Candidate:
    posting: JobPosting
    profile_id: int
    match: MatchResult


def select_new_matches(
    session: Session, postings: list[JobPosting], profiles: list[ProfileSpec], now: datetime
) -> tuple[list[Candidate], dict]:
    stats = {"seen": 0, "duplicate": 0, "filtered": 0, "new": 0}
    cutoff = now - DEDUPE_WINDOW
    seen_ids: set[tuple[str, str]] = set()
    seen_keys: set[str] = set()
    out: list[Candidate] = []

    for p in postings:
        stats["seen"] += 1
        key = dedupe_key(p.company, p.title)
        ident = (p.portal, p.portal_job_id)
        if ident in seen_ids or key in seen_keys or _exists(session, p, key, cutoff):
            stats["duplicate"] += 1
            continue

        best: tuple[MatchResult, int] | None = None
        for prof in sorted(profiles, key=lambda x: x.id):
            m = evaluate(p, prof, now)
            if m is not None and (best is None or m.score > best[0].score):
                best = (m, prof.id)
        if best is None:
            stats["filtered"] += 1
            continue

        seen_ids.add(ident)
        seen_keys.add(key)
        out.append(Candidate(posting=p, profile_id=best[1], match=best[0]))
        stats["new"] += 1
    return out, stats


def _exists(session: Session, p: JobPosting, key: str, cutoff: datetime) -> bool:
    if p.portal == "workday" and _workday_posting_stored_via_naukri(session, p):
        return True
    by_id = select(Job.id).where(Job.portal == p.portal, Job.portal_job_id == p.portal_job_id)
    if session.scalars(by_id.limit(1)).first() is not None:
        return True
    by_key = (
        select(Application.id)
        .join(Job, Application.job_id == Job.id)
        .where(Job.dedupe_key == key, Application.created_at >= cutoff)
    )
    return session.scalars(by_key.limit(1)).first() is not None


def store_match(session: Session, c: Candidate, detail: JobDetail, now: datetime,
                auto_apply: bool = False, handoff_auto_apply: bool = False) -> Application:
    p = c.posting
    job = Job(
        portal=p.portal,
        portal_job_id=p.portal_job_id,
        title=p.title,
        company=p.company,
        url=p.url,
        location_text=p.location_text,
        salary_text=p.salary_text,
        description=detail.description or p.description,
        work_mode=p.work_mode,
        job_type=p.job_type,
        company_type=p.company_type,
        exp_min=p.exp_min,
        exp_max=p.exp_max,
        posted_at=p.posted_at,
        skills=list(p.skills),
        emails=list(detail.emails),
        external_url=detail.external_url,
        external_kind=external_kind(detail.external_url),
        dedupe_key=dedupe_key(p.company, p.title),
        first_seen_at=now,
    )
    # A fallback detail (complete=False) has no external_url, so it may be a company-site job: Review.
    # A Workday redirect queues for the Workday adapter (its own auto-apply decision); any other
    # external kind is Review.
    wanted = {None: auto_apply, "workday": handoff_auto_apply}.get(job.external_kind, False)
    queued = wanted and detail.complete
    if p.portal == "naukri" and job.external_kind == "workday":
        _upsert_workday_company(session, detail.external_url, p.company)
    app = Application(
        job=job,
        profile_id=c.profile_id,
        score=c.match.score,
        matched_keywords=list(c.match.matched_keywords),
        status="queued" if queued else "matched",
        created_at=now,
        updated_at=now,
    )
    app.events.append(ApplicationEvent(kind="matched", source=p.portal, at=now))
    if queued:
        app.events.append(ApplicationEvent(kind="queued", source="auto", at=now))
    session.add(app)
    session.commit()
    return app

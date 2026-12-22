from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from urllib.parse import urlparse

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from . import misses
from .matching import MatchResult, ProfileSpec, evaluate, evaluate_hard_rules, reject_reason
from .models import SOURCE_PORTALS, Application, ApplicationEvent, Job, SeenPosting, WorkdayCompany
from .portals.base import HANDOFF_KINDS, JobDetail, JobPosting, can_queue, external_kind
from .portals.workday.urls import normalise_workday_url, parse_careers_url, workday_requisition

DEDUPE_WINDOW = timedelta(days=30)
PRO_INVITE_MAX_AGE = timedelta(days=2)  # older Pro invites are dropped; NVites have no age limit
_NOISE = {"pvt", "private", "ltd", "limited", "inc", "llp", "co"}


def _norm(s: str) -> str:
    tokens = re.sub(r"[^a-z0-9]+", " ", s.lower()).split()
    return " ".join(t for t in tokens if t not in _NOISE)


def dedupe_key(company: str, title: str) -> str:
    return f"{_norm(company)}|{_norm(title)}"


def _same_workday_job(url_a: str | None, url_b: str | None) -> bool:
    na, nb = normalise_workday_url(url_a), normalise_workday_url(url_b)
    if na and na.lower() == (nb or "").lower():
        return True
    ra = workday_requisition(url_a)
    return ra is not None and ra == workday_requisition(url_b)


def _host_like(url: str | None):
    host = (urlparse(url or "").hostname or "").lower()
    return host or None


def _redirecting_job(session: Session, url: str | None) -> Job | None:
    """A stored Naukri redirect (any Naukri job with external_kind workday) pointing at this job."""
    host = _host_like(url)
    if host is None:
        return None
    stmt = select(Job).where(Job.external_kind == "workday", func.lower(Job.external_url).contains(host))
    return next((j for j in session.scalars(stmt) if _same_workday_job(url, j.external_url)), None)


def _redirects_to_same_job(session: Session, url: str | None) -> bool:
    return _redirecting_job(session, url) is not None


def _find_workday_job(session: Session, url: str | None) -> Job | None:
    """A Workday-portal job (watch list) for this URL, matched by URL or tenant:requisition id."""
    ref = workday_requisition(url)
    host = _host_like(url)
    if ref is None and host is None:
        return None
    clauses = []
    if ref is not None:
        clauses.append(func.lower(Job.portal_job_id) == f"{ref[0]}:{ref[1]}")
    if host is not None:
        clauses.append(func.lower(Job.url).contains(host))
    stmt = select(Job).where(Job.portal == "workday", or_(*clauses))
    for job in session.scalars(stmt):
        if _same_workday_job(url, job.url) or (ref is not None and job.portal_job_id.lower() == f"{ref[0]}:{ref[1]}"):
            return job
    return None


def _stored_greenhouse_job(session: Session, url: str | None) -> bool:
    """Any stored job that is this Greenhouse job (same board token and job id), whether found on the
    board itself or handed off from another portal: company names differ between sources."""
    from .portals.greenhouse.urls import parse_job_url

    gh = parse_job_url(url)
    if gh is None:
        return False
    stmt = select(Job.url, Job.external_url).where(or_(Job.url.contains(gh.job_id), Job.external_url.contains(gh.job_id)))
    for job_url, ext in session.execute(stmt):
        for u in (job_url, ext):
            other = parse_job_url(u)
            if other is not None and (other.token, other.job_id) == (gh.token, gh.job_id):
                return True
    return False


def _stored_workday_job(session: Session, url: str | None) -> bool:
    return _find_workday_job(session, url) is not None


def already_stored(session: Session, p: JobPosting, detail: JobDetail, now: datetime) -> str | None:
    """Why this posting must not be stored (a reason), or None. Call it synchronously right before
    store_match: another portal's scan may have stored the same job since discovery."""
    if _exists(session, p, dedupe_key(p.company, p.title), now - DEDUPE_WINDOW):
        return "already stored"
    if p.portal == "greenhouse" or external_kind(detail.external_url) == "greenhouse":
        if _stored_greenhouse_job(session, detail.external_url or p.url):
            return "Greenhouse job already stored"
        return None
    if p.portal == "workday":
        return None
    if external_kind(detail.external_url) == "workday":
        if _stored_workday_job(session, detail.external_url):
            return "Workday job already stored"
        if _redirects_to_same_job(session, detail.external_url):
            return "another Naukri job redirects to the same Workday job"
    return None


def remember_seen(session: Session, p: JobPosting, reason: str, now: datetime) -> None:
    if not session.scalar(select(SeenPosting.id).where(SeenPosting.portal == p.portal,
                                                       SeenPosting.portal_job_id == p.portal_job_id)):
        session.add(SeenPosting(portal=p.portal, portal_job_id=p.portal_job_id, reason=reason, seen_at=now))
        session.commit()


def _upsert_workday_company(session: Session, external_url: str, name: str, source: str = "naukri") -> None:
    try:
        site = parse_careers_url(external_url)
    except ValueError:
        return
    exists = session.scalar(select(WorkdayCompany.id).where(func.lower(WorkdayCompany.host) == site.host.lower(),
                                                            func.lower(WorkdayCompany.site) == site.site.lower()))
    if exists is None:
        session.add(WorkdayCompany(name=name, careers_url=f"https://{site.host}/{site.site}", host=site.host,
                                   tenant=site.tenant, site=site.site, source=source, enabled=True))


def _upsert_greenhouse_company(session: Session, external_url: str, name: str, source: str = "naukri") -> None:
    from .models import GreenhouseCompany
    from .portals.greenhouse.urls import parse_job_url

    job = parse_job_url(external_url)
    if job is None:
        return
    exists = session.scalar(select(GreenhouseCompany.id).where(GreenhouseCompany.token == job.token,
                                                               GreenhouseCompany.api_host == job.api_host))
    if exists is None:
        session.add(GreenhouseCompany(name=name or job.token, token=job.token, api_host=job.api_host, source=source))


def upsert_handoff_company(session: Session, url: str, name: str, source: str) -> None:
    """A hand-off link puts its company on that robot's scan list (Workday tenants, Greenhouse boards)."""
    kind = external_kind(url)
    if kind == "workday":
        _upsert_workday_company(session, url, name, source)
    elif kind == "greenhouse":
        _upsert_greenhouse_company(session, url, name, source)


def is_invite(p: JobPosting) -> bool:
    """A Naukri invite. A LinkedIn post carries InviteInfo too (how to reach the poster), but it is
    scored and de-duplicated like any posting."""
    return p.invite is not None and p.invite.source != "linkedin_post"


def _apply_invite(job: Job, p: JobPosting) -> None:
    job.invite_kind, job.invite_source = p.invite.kind, p.invite.source
    job.invite_form_url, job.invite_message = p.invite.form_url, p.invite.message
    job.invite_reply_to, job.invite_mail_id = p.invite.reply_to, p.invite.mail_id


# Past the point where an invite is news: the application already went out.
_POST_APPLY = ("applied", "interview", "rejected", "offer")


def absorb_invite(session: Session, p: JobPosting, now: datetime, detail: JobDetail | None = None) -> bool | None:
    """An invite posting for a job we already store (same portal id, same company+title in the dedupe
    window, or, given the fetched detail, the same Workday job). None: no such job. True: marked it
    invited. False: found, but nothing markable (post-apply, or already marked). Never writes a
    SeenPosting row."""
    by_id = session.scalars(select(Job).where(Job.portal == p.portal, Job.portal_job_id == p.portal_job_id)).all()
    by_key = session.scalars(
        select(Job).join(Application, Application.job_id == Job.id)
        .where(Job.dedupe_key == dedupe_key(p.company, p.title), Application.created_at >= now - DEDUPE_WINDOW)
        .order_by(Application.created_at.desc(), Application.id.desc())).all()
    found = [*by_id, *by_key]
    if detail is not None and external_kind(detail.external_url) == "workday":
        found += [j for j in (_find_workday_job(session, detail.external_url),
                              _redirecting_job(session, detail.external_url)) if j is not None]
    found = [j for j in found if j.application is not None]
    if not found:
        return None
    # Prefer a not-yet-applied application, keeping the order above (id match, newest key match).
    job = next((j for j in found if j.application.status not in _POST_APPLY and j.invite_kind is None), None)
    if job is None:
        return False
    _apply_invite(job, p)
    if job.portal_job_id != p.portal_job_id:
        # Invite ids are another id space than search ids: this job keeps its job-page apply path.
        job.invite_mail_id = None
    # Marking never changes the status: a form/mail invite on an already-queued job stays queued.
    job.application.events.append(ApplicationEvent(kind="invited", source=p.invite.source, at=now))
    session.commit()
    return True


@dataclass
class Candidate:
    posting: JobPosting
    profile_id: int
    match: MatchResult
    # Listed with a title only: the keyword minimum is checked once the detail page is read.
    rescore: bool = False


# Portals whose search results carry no job text: their keyword score waits for the detail page.
TEXT_FROM_DETAILS = frozenset({"workday"})


def text_later(p: JobPosting) -> bool:
    return p.portal in TEXT_FROM_DETAILS and not p.description.strip() and not p.skills


def count_filtered(stats: dict, reason: str) -> None:
    stats["filtered"] += 1
    by = stats.setdefault("filtered_by", {})
    by[reason] = by.get(reason, 0) + 1


def _stale_pro_invite(p: JobPosting, now: datetime) -> bool:
    if p.invite is None or p.invite.source != "pro" or p.posted_at is None:
        return False
    at = p.posted_at if p.posted_at.tzinfo else p.posted_at.replace(tzinfo=timezone.utc)
    ref = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    return at < ref - PRO_INVITE_MAX_AGE


def select_new_matches(
    session: Session, postings: list[JobPosting], profiles: list[ProfileSpec], now: datetime
) -> tuple[list[Candidate], dict]:
    """Candidates for new matches, plus stats. Side effect: an invite posting for a stored job marks
    that job invited (and commits) instead of becoming a candidate."""
    stats = {"seen": 0, "duplicate": 0, "filtered": 0, "new": 0}
    cutoff = now - DEDUPE_WINDOW
    seen_ids: set[tuple[str, str]] = set()
    seen_keys: set[str] = set()
    out: list[Candidate] = []

    for p in postings:
        stats["seen"] += 1
        key = dedupe_key(p.company, p.title)
        ident = (p.portal, p.portal_job_id)
        if _stale_pro_invite(p, now):
            count_filtered(stats, "too_old")
            continue
        if is_invite(p) and ident not in seen_ids and key not in seen_keys:
            absorbed = absorb_invite(session, p, now)
            if absorbed is not None:
                # Remembered past the dedupe window: the inbox keeps showing it as not applied.
                remember_seen(session, p, "invite absorbed", now)
                stats["duplicate"] += 1
                if absorbed:
                    stats["invites_marked"] = stats.get("invites_marked", 0) + 1
                continue
        if ident in seen_ids or key in seen_keys or _exists(session, p, key, cutoff):
            stats["duplicate"] += 1
            continue

        best: tuple[MatchResult, int] | None = None
        reason = None
        for prof in sorted(profiles, key=lambda x: x.id):
            if is_invite(p):  # lowest-id profile that passes the hard rules
                m = evaluate_hard_rules(p, prof)
                if m is not None:
                    best = (m, prof.id)
                    break
                continue
            m = evaluate(p, prof, now, check_score=not text_later(p))
            if m is None and reason is None:
                reason = reject_reason(p, prof, now, check_score=not text_later(p))
            if m is not None and (best is None or m.score > best[0].score):
                best = (m, prof.id)
        if best is None:
            count_filtered(stats, reason or "invite_rules")
            if not is_invite(p) and p.found_via != "invite":
                misses.record(session, p, profiles, now, title_only=text_later(p))
            continue

        seen_ids.add(ident)
        seen_keys.add(key)
        out.append(Candidate(posting=p, profile_id=best[1], match=best[0], rescore=text_later(p)))
        stats["new"] += 1
    misses.tidy(session, now)
    session.commit()
    return out, stats


def _exists(session: Session, p: JobPosting, key: str, cutoff: datetime) -> bool:
    if session.scalars(select(SeenPosting.id).where(SeenPosting.portal == p.portal,
                                                    SeenPosting.portal_job_id == p.portal_job_id).limit(1)).first():
        return True
    if p.portal == "workday" and _redirects_to_same_job(session, p.url):
        return True  # a Naukri redirect to this very Workday job is already stored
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
                auto_apply: bool = False, handoff_auto_apply: bool | dict[str, bool] = False) -> Application:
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
        found_via=p.found_via,
        first_seen_at=now,
    )
    if p.invite is not None:
        _apply_invite(job, p)
    # A fallback detail (complete=False) has no external_url, so it may be a company-site job: Review.
    # A Workday redirect queues for the Workday adapter (its own auto-apply decision); any other
    # external kind is Review.
    # A bare bool is the Workday decision (older callers); a dict decides per hand-off robot.
    handoff = handoff_auto_apply if isinstance(handoff_auto_apply, dict) else {"workday": handoff_auto_apply}
    wanted = auto_apply if job.external_kind is None else handoff.get(job.external_kind, False)
    if p.portal == "linkedin" and job.external_kind == "other":
        wanted = auto_apply  # can_queue then admits only a linkedin.com link (an Easy Apply candidate)
    # Form and mail invites need the owner (a form to fill, a mail to send): always Review.
    queued = wanted and can_queue(job) and detail.complete and (p.invite is None or p.invite.kind == "direct")
    if p.portal in ("naukri", *SOURCE_PORTALS) and job.external_kind in HANDOFF_KINDS:
        upsert_handoff_company(session, detail.external_url, p.company, p.portal)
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
    misses.forget(session, p.portal, p.portal_job_id)
    session.commit()
    return app

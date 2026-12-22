"""Jobs that match the owner's skills but that a profile setting filtered out: kept once per job (a scan sees
the same posting again and again), and turned into "change this and N more would have matched" suggestions.
The reasons are worked out against the profile as it is now, so a changed setting is seen at once."""
from __future__ import annotations

import logging
import re
from collections import Counter
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .matching import (ProfileSpec, _city_names, _score, failed_rules, is_blocked, is_remote_text,
                       posting_experience)
from .models import Application, Job, MissedJob, Profile
from .portals.base import JobPosting
from .salary import parse_ctc_lpa
from .skills import display_name, group_of, skills_in

log = logging.getLogger(__name__)

KEEP = timedelta(days=30)  # a job not seen for this long is forgotten
WINDOW_DAYS = 14
NEAR_SCORE = 30  # this far under the minimum still counts as "matches your skills"
MAX_JOBS = 60
MAX_SUGGESTIONS = 8
PER_FIELD = 4
DAY_STEPS = (7, 14, 30)
EXP_REACH = 2  # years a suggestion may widen the experience range by
FIELDS = ("posted_within_days", "locations", "exp_min", "exp_max", "min_score", "keywords", "job_types",
          "work_modes", "company_types", "min_ctc_lpa")
# Cities worth suggesting: the jobs also name places abroad, which are listed but never suggested.
CITIES = tuple((
    "Pune Bangalore Mumbai Hyderabad Chennai Kolkata Delhi Gurgaon Noida Faridabad Ghaziabad Ahmedabad Vadodara Surat "
    "Jaipur Indore Bhopal Nagpur Nashik Coimbatore Kochi Thiruvananthapuram Mysore Mangalore Visakhapatnam Vijayawada "
    "Chandigarh Mohali Lucknow Bhubaneswar Goa Panaji Patna Kanpur Dehradun Ranchi Raipur Madurai Thane").split())
_WORK_MODES = {"remote": "remote", "hybrid": "hybrid", "office": "office"}
_JOB_TYPES = {"full_time": "full-time", "contract": "contract"}


def record(session: Session, posting: JobPosting, profiles: list[ProfileSpec], now: datetime, title_only: bool) -> None:
    """Remember one filtered posting when it matches the skills of a profile. Never costs a scan its matches."""
    try:
        with session.begin_nested():
            _save(session, posting, profiles, now, title_only)
    except Exception:
        log.warning("could not keep a filtered job for Analytics", exc_info=True)


def _save(session: Session, p: JobPosting, profiles: list[ProfileSpec], now: datetime, title_only: bool) -> None:
    scores = {}
    for prof in profiles:
        if is_blocked(p, prof):
            continue
        score = _score(p, prof).score
        if score and title_only:  # the list shows a title only: one of the owner's words in it is enough
            score = max(score, prof.min_score)
        if score > 0 and score >= prof.min_score - NEAR_SCORE:
            scores[str(prof.id)] = score
    row = session.scalar(select(MissedJob).where(MissedJob.portal == p.portal, MissedJob.portal_job_id == p.portal_job_id))
    if not scores:
        if row is not None:
            session.delete(row)
        return
    if row is None:
        from .ingest import dedupe_key

        row = MissedJob(portal=p.portal, portal_job_id=p.portal_job_id, first_seen_at=now,
                        dedupe_key=dedupe_key(p.company, p.title))
        session.add(row)
    named = [*p.skills, *(display_name(i) for i in skills_in(p.description))]
    row.title, row.company, row.url, row.location_text = p.title, p.company, p.url, p.location_text
    row.salary_text, row.work_mode, row.job_type, row.company_type = p.salary_text, p.work_mode, p.job_type, p.company_type
    row.exp_min, row.exp_max = posting_experience(p)
    row.posted_at, row.scores, row.last_seen_at = p.posted_at, scores, now
    row.skills = list({s.lower(): s for s in named if s.strip()}.values())[:40]


def tidy(session: Session, now: datetime) -> None:
    session.execute(delete(MissedJob).where(MissedJob.last_seen_at < now - KEEP))


def forget(session: Session, portal: str, portal_job_id: str) -> None:
    session.execute(delete(MissedJob).where(MissedJob.portal == portal, MissedJob.portal_job_id == portal_job_id))


def _posting(r: MissedJob) -> JobPosting:
    return JobPosting(portal=r.portal, portal_job_id=r.portal_job_id, title=r.title, company=r.company, url=r.url,
                      posted_at=r.posted_at, location_text=r.location_text, work_mode=r.work_mode, job_type=r.job_type,
                      company_type=r.company_type, exp_min=r.exp_min, exp_max=r.exp_max, salary_text=r.salary_text)


def _open(session: Session, now: datetime) -> list[tuple[MissedJob, Profile, tuple[str, ...], int]]:
    """Every job still filtered out, with the profile it comes closest to and the rules it fails there."""
    profiles = {str(p.id): p for p in session.scalars(select(Profile).where(Profile.archived.is_(False)))}
    since = now - timedelta(days=WINDOW_DAYS)
    stored = set(session.scalars(select(Job.dedupe_key).join(Application, Application.job_id == Job.id)
                                 .where(Application.created_at >= now - timedelta(days=60))))
    out, keys = [], set()
    for r in session.scalars(select(MissedJob).where(MissedJob.last_seen_at >= since)
                             .order_by(MissedJob.first_seen_at.desc(), MissedJob.id.desc())):
        if r.dedupe_key in stored or r.dedupe_key in keys:
            continue
        best = None
        for pid, score in (r.scores or {}).items():
            prof = profiles.get(pid)
            if prof is None:
                continue
            spec, posting = prof.to_spec(), _posting(r)
            # The age is the one it had when first found, not its age today.
            if is_blocked(posting, spec):
                continue
            failed = list(failed_rules(posting, spec, r.first_seen_at))
            if score < prof.min_score:
                failed.append("keywords")
            if best is None or len(failed) < len(best[2]):
                best = (r, prof, tuple(failed), score)
        if best is None or not best[2]:
            continue  # it passes now: the next scan brings it
        keys.add(r.dedupe_key)
        out.append(best)
    return out


def _cities(r: MissedJob) -> set[str]:
    if is_remote_text(r.location_text) or (r.work_mode or "").lower() == "remote":
        found = {"Remote"}
    else:
        found = set()
    for name in CITIES:
        if any(re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", r.location_text, re.I) for n in _city_names(name)):
            found.add(name)
    return found


def _changes(r: MissedJob, prof: Profile, rule: str, score: int) -> list[tuple[str, object]]:
    """The (field, value) changes that would each let this job through."""
    if rule == "too_old":
        age = (r.first_seen_at - r.posted_at).total_seconds() / 86400
        return [("posted_within_days", d) for d in DAY_STEPS if d > prof.posted_within_days and age <= d]
    if rule == "location":
        return [("locations", c) for c in _cities(r)]
    if rule == "experience":
        if r.exp_min is not None and prof.exp_max is not None and prof.exp_max < r.exp_min <= prof.exp_max + EXP_REACH:
            return [("exp_max", y) for y in range(r.exp_min, prof.exp_max + EXP_REACH + 1)]
        if r.exp_max is not None and prof.exp_min is not None and prof.exp_min - EXP_REACH <= r.exp_max < prof.exp_min:
            return [("exp_min", y) for y in range(max(0, prof.exp_min - EXP_REACH), r.exp_max + 1)]
        return []
    if rule == "keywords":
        out: list[tuple[str, object]] = [("min_score", score)]
        step = 100 / min(len(prof.keywords) + 1, 5)
        hits = round(score * min(len(prof.keywords), 5) / 100)
        if (hits + 1) * step >= prof.min_score:
            have = {group_of(k) if group_of(k) is not None else k.strip().lower() for k in prof.keywords}
            out += [("keywords", s) for s in r.skills or []
                    if (group_of(s) if group_of(s) is not None else s.strip().lower()) not in have]
        return out
    if rule in ("job_type", "work_mode", "company_type"):
        value = getattr(r, rule)
        return [(rule + "s", value)] if value else []
    if rule == "salary":
        ctc = parse_ctc_lpa(r.salary_text)
        return [("min_ctc_lpa", int(ctc[1]))] if ctc else []
    return []


def _text(field: str, value, n: int) -> tuple[str, str]:
    """(what the change is, its button)."""
    jobs = f"{n} job{'' if n == 1 else 's'}"
    were = "was" if n == 1 else "were"
    if field == "posted_within_days":
        return f"{jobs} {were} older than you accept. Take jobs up to {value} days old.", f"Use {value} days"
    if field == "locations" and value == "Remote":
        return f"{jobs} {were} remote, and Remote is not in your locations.", "Add Remote"
    if field == "locations":
        return f"{jobs} {were} in {value}, which is not in your locations.", f"Add {value}"
    if field == "exp_max":
        return f"{jobs} wanted a little more experience than your range, up to {value} years.", f"Raise to {value} years"
    if field == "exp_min":
        return f"{jobs} asked for less experience than your range starts at.", f"Start at {value} years"
    if field == "min_score":
        return f"{jobs} had some of your keywords, but fewer than your minimum match score.", f"Lower to {value}"
    if field == "keywords":
        return f"{jobs} asked for {value}. If you have that skill, add it to your keywords.", f"Add {value}"
    if field == "job_types":
        return f"{jobs} {were} {_JOB_TYPES.get(value, value)}, a type you don't take.", f"Add {_JOB_TYPES.get(value, value)}"
    if field == "work_modes":
        return f"{jobs} {were} {_WORK_MODES.get(value, value)}, a way of working you don't take.", f"Add {value}"
    if field == "company_types":
        return f"{jobs} {were} at a company type you don't take: {value}.", f"Add {value}"
    return f"{jobs} paid just under your minimum salary.", f"Lower to {value} LPA"


def _suggestions(rows) -> list[dict]:
    gains: Counter = Counter()
    names: dict[int, Profile] = {}
    for r, prof, failed, score in rows:
        if len(failed) != 1:
            continue
        names[prof.id] = prof
        for field, value in {(f, v) for f, v in _changes(r, prof, failed[0], score)}:
            gains[(prof.id, field, value)] += 1
    # A lower minimum also lets in every better score.
    for (pid, field, value) in list(gains):
        if field == "min_score":
            gains[(pid, field, value)] = sum(1 for _, p, f, s in rows if p.id == pid and f == ("keywords",) and s >= value)
        elif field == "min_ctc_lpa":
            gains[(pid, field, value)] = sum(
                1 for r, p, f, _ in rows if p.id == pid and f == ("salary",) and parse_ctc_lpa(r.salary_text)[1] >= value)
    ranked = sorted(gains.items(), key=lambda kv: (-kv[1], kv[0][2] != "Remote", str(kv[0][2])))
    per: Counter = Counter()
    out = []
    for (pid, field, value), n in ranked:
        # One-value settings get one suggestion, the smallest change that brings the most.
        limit = PER_FIELD if field in ("locations", "keywords") else 1
        if field in ("posted_within_days", "exp_max", "exp_min", "min_score", "min_ctc_lpa"):
            same = [(v, g) for (p2, f2, v), g in gains.items() if (p2, f2) == (pid, field)]
            most = max(g for _, g in same)
            pick = [v for v, g in same if g * 2 >= most]  # at least half of the best gain, with the least change
            value = min(pick) if field in ("posted_within_days", "exp_max") else max(pick)
            n = dict(same)[value]
        if per[(pid, field)] >= limit:
            continue
        per[(pid, field)] += 1
        text, button = _text(field, value, n)
        out.append({"id": f"{pid}:{field}:{value}", "profile_id": pid, "profile": names[pid].name, "gain": n,
                    "text": text, "button": button})
    return sorted(out, key=lambda s: -s["gain"])[:MAX_SUGGESTIONS]


def report(session: Session, now: datetime) -> dict:
    from .funnel import REASON_LABELS

    rows = _open(session, now)
    count = Counter(f[0] if len(f) == 1 else "several" for _, _, f, _ in rows)
    labels = {**REASON_LABELS, "several": "more than one reason"}
    ordered = sorted(rows, key=lambda x: (len(x[2]), -x[3]))
    return {
        "days": WINDOW_DAYS,
        "total": len(rows),
        "reasons": [{"reason": k, "label": labels.get(k, k), "count": n} for k, n in count.most_common()],
        "suggestions": _suggestions(rows),
        "jobs": [{"id": r.id, "portal": r.portal, "title": r.title, "company": r.company, "url": r.url,
                  "location": r.location_text, "reasons": list(f), "labels": [labels.get(x, x) for x in f], "score": s}
                 for r, _, f, s in ordered[:MAX_JOBS]],
    }


def apply(session: Session, suggestion_id: str, now: datetime) -> Profile | None:
    """Make the change of a suggestion that is still on offer; None when it no longer is."""
    if suggestion_id not in {s["id"] for s in _suggestions(_open(session, now))}:
        return None
    pid, field, value = suggestion_id.split(":", 2)
    prof = session.get(Profile, int(pid))
    if prof is None or field not in FIELDS:
        return None
    current = getattr(prof, field)
    if isinstance(current, list):
        if value.lower() not in {str(v).lower() for v in current}:
            setattr(prof, field, [*current, value])
    else:
        setattr(prof, field, int(value))
    session.commit()
    return prof


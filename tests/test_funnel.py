from datetime import timedelta

from helpers import NOW
from sqlalchemy import select

from jobapp import funnel
from jobapp.models import Application, ApplicationEvent, PortalState, ScanLog


def _log(session, portal, at, **stats):
    session.add(ScanLog(portal=portal, at=at, stats=stats))
    session.commit()


def test_sum_logs_adds_counts_and_reasons(session):
    _log(session, "workday", NOW, seen=10, duplicate=1, filtered=8, new=1, filtered_by={"keywords": 6, "location": 2})
    _log(session, "workday", NOW, seen=5, filtered=5, filtered_by={"keywords": 5})
    _log(session, "naukri", NOW, seen=99)
    got = funnel.funnel(session, "workday", NOW - timedelta(hours=1), NOW + timedelta(hours=1))
    assert got == {"seen": 15, "duplicate": 1, "filtered": 13, "new": 1,
                   "filtered_by": {"keywords": 11, "location": 2}}
    assert list(got["filtered_by"]) == ["keywords", "location"]  # most first


def test_stuck_needs_plenty_seen_and_nothing_matched(session):
    assert funnel.stuck_text(session, "workday", NOW) is None
    _log(session, "workday", NOW - timedelta(hours=3), seen=60, filtered=60, filtered_by={"keywords": 60})
    text = funnel.stuck_text(session, "workday", NOW)
    assert "Found 60 jobs" in text and "too few keywords" in text
    _log(session, "workday", NOW - timedelta(hours=1), seen=5, new=1)
    assert funnel.stuck_text(session, "workday", NOW) is None
    # older than 48 h does not count
    assert funnel.stuck_text(session, "naukri", NOW) is None


def test_stuck_push_at_most_once_a_day(session, monkeypatch):
    sent = []
    monkeypatch.setattr(funnel.push, "notify", lambda *a, **k: sent.append(a))
    _log(session, "workday", NOW, seen=60, filtered=60)
    state = session.get(PortalState, "workday") or PortalState(portal="workday")
    session.add(state)
    funnel.notify_if_stuck(session, state, NOW, "Workday")
    funnel.notify_if_stuck(session, state, NOW + timedelta(hours=2), "Workday")
    assert len(sent) == 1 and sent[0][0] == "source_stuck"
    funnel.notify_if_stuck(session, state, NOW + timedelta(hours=25), "Workday")
    assert len(sent) == 2


def test_queue_all_takes_only_jobs_the_portal_can_apply(owner_client, session, make_job):
    def app(**job):
        j = make_job(**job)
        a = Application(job_id=j.id, score=50, matched_keywords=[], status="matched")
        session.add(a)
        session.commit()
        return a.id

    native = app()
    company_site = app(external_kind="other", external_url="https://acme.example/jobs/1")
    to_workday = app(external_kind="workday", external_url="https://acme.wd3.myworkdayjobs.com/x/job/1")
    portals = {p["portal"]: p for p in owner_client.get("/api/home").json()["worker"]["portals"]}
    assert portals["naukri"]["ready_to_queue"] == 1
    assert portals["naukri"]["funnel"]["seen"] == 0 and portals["naukri"]["stuck"] is None

    assert owner_client.post("/api/portals/naukri/queue-ready").json() == {"queued": 1}
    session.expire_all()
    status = {a.id: a.status for a in session.scalars(select(Application))}
    assert status == {native: "queued", company_site: "matched", to_workday: "matched"}
    [ev] = session.scalars(select(ApplicationEvent).where(ApplicationEvent.application_id == native)).all()
    assert (ev.kind, ev.source) == ("queued", "owner")
    assert owner_client.post("/api/portals/naukri/queue-ready").json() == {"queued": 0}


def test_queue_all_skips_jobs_below_the_current_minimum_score(owner_client, session, make_job, profile_row):
    def app(score):
        j = make_job()
        a = Application(job_id=j.id, profile_id=profile_row.id, score=score, matched_keywords=[], status="matched")
        session.add(a)
        session.commit()
        return a.id

    low, high = app(40), app(80)
    profile_row.min_score = 69  # raised after both were matched
    session.commit()
    assert owner_client.post("/api/portals/naukri/queue-ready").json() == {"queued": 1}
    session.expire_all()
    assert session.get(Application, low).status == "matched" and session.get(Application, high).status == "queued"


def test_a_failed_apply_can_be_skipped(owner_client, session, make_job):
    j = make_job()
    a = Application(job_id=j.id, score=50, matched_keywords=[], status="failed", last_error="HP needs: located in US?")
    session.add(a)
    session.commit()
    assert owner_client.post(f"/api/applications/{a.id}/skip").json()["status"] == "skipped"

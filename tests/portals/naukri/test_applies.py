from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from jobapp.models import Application, ApplicationEvent
from jobapp.portals.base import PortalError, PortalNeedsLogin
from jobapp.portals.naukri import selectors as S
from jobapp.portals.naukri.adapter import NaukriAdapter
from jobapp.portals.naukri.applies import RecruiterAction, note_recruiter_actions, parse_applies

from helpers import FakeBrowser, fake_capture

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 12, 13, 18, 0, tzinfo=timezone.utc)


def status(i, value, when="2026-12-13 20:46:36"):
    return {"statusId": i, "appId": None, "count": 1, "dateTime": when, "statusValue": value, "modifiedDate": when}


# Shape observed on the Applies page 2026-12-13 (applyapi/v5/history); values made up.
BODY = {"applyDetails": [
    {"jobId": "101226000001", "status": [status(1, "Applied"), status(2, "Application Sent"),
                                         status(4, "Application Viewed", "2026-12-13 21:00:00")]},
    {"jobId": "101226000002", "status": [status(1, "Applied"), status(7, "Not Shortlisted", "2026-12-12 10:15:00")]},
    {"jobId": "101226000003", "status": [status(1, "Applied"), status(2, "Application Sent")]},
    {"jobId": "", "status": [status(4, "Application Viewed")]},
    "odd",
]}


def test_parse_applies_reads_viewed_and_not_shortlisted():
    assert parse_applies(BODY, IST) == [
        RecruiterAction("101226000001", "viewed", datetime(2026, 12, 13, 15, 30, tzinfo=timezone.utc)),
        RecruiterAction("101226000002", "not_shortlisted", datetime(2026, 12, 12, 4, 45, tzinfo=timezone.utc)),
    ]


def test_parse_applies_tolerates_an_empty_or_odd_body():
    assert parse_applies({}, IST) == [] and parse_applies({"applyDetails": None}, IST) == []
    bad_date = {"applyDetails": [{"jobId": "1", "status": [status(4, "Application Viewed", "soon")]}]}
    assert parse_applies(bad_date, IST) == [RecruiterAction("1", "viewed", None)]


def test_note_adds_each_event_once_to_the_matching_naukri_job(session, make_job):
    j = make_job(portal="naukri", portal_job_id="101226000001")
    other = make_job(portal="workday", portal_job_id="101226000002")
    a = Application(job_id=j.id, status="applied")
    b = Application(job_id=other.id, status="applied")
    session.add_all([a, b])
    session.commit()
    at = datetime(2026, 12, 13, 15, 30, tzinfo=timezone.utc)
    acts = [RecruiterAction("101226000001", "viewed", at), RecruiterAction("101226000002", "not_shortlisted", at),
            RecruiterAction("999", "viewed", None)]
    assert note_recruiter_actions(session, acts, NOW) == 1
    assert note_recruiter_actions(session, acts, NOW) == 0
    ev = session.scalars(select(ApplicationEvent).where(ApplicationEvent.application_id == a.id)).all()
    assert [(e.kind, e.source, e.at) for e in ev] == [("viewed", "naukri", at)]
    assert a.status == "applied"  # the owner decides what a view or a rejection means


def test_note_uses_now_when_naukri_gave_no_date(session, make_job):
    j = make_job(portal="naukri", portal_job_id="5")
    a = Application(job_id=j.id, status="applied")
    session.add(a)
    session.commit()
    note_recruiter_actions(session, [RecruiterAction("5", "viewed", None)], NOW)
    assert session.scalars(select(ApplicationEvent.at)).one().replace(tzinfo=timezone.utc) == NOW


def adapter(monkeypatch, status_code=200, data=None, final_url="https://www.naukri.com/myapply/historypage"):
    a = NaukriAdapter(FakeBrowser())
    seen = []

    async def capture(page, url, marker):
        seen.append((url, marker))
        return await fake_capture(status_code, data, final_url)(page, url, marker)

    monkeypatch.setattr(a, "_capture_json", capture)
    return a, seen


async def test_read_applies_reads_the_applies_page_at_most_every_six_hours(monkeypatch):
    a, seen = adapter(monkeypatch, data=BODY)
    acts = await a.read_applies(NOW)
    assert seen == [(S.APPLIES_URL, S.APPLIES_MARKER)] and len(acts) == 2
    assert await a.read_applies(NOW + timedelta(hours=5)) is None and len(seen) == 1
    assert await a.read_applies(NOW + timedelta(hours=6)) is not None and len(seen) == 2


async def test_read_applies_login_wall_and_errors(monkeypatch):
    a, _ = adapter(monkeypatch, final_url="https://www.naukri.com/nlogin/login")
    with pytest.raises(PortalNeedsLogin):
        await a.read_applies(NOW)
    a, _ = adapter(monkeypatch, status_code=500)
    with pytest.raises(PortalError):
        await a.read_applies(NOW)
    assert await a.read_applies(NOW + timedelta(minutes=1)) is None  # a failed read also waits


def test_note_skips_jobs_not_applied_to(session, make_job):
    j = make_job(portal="naukri", portal_job_id="8")
    a = Application(job_id=j.id, status="matched")
    session.add(a)
    session.commit()
    assert note_recruiter_actions(session, [RecruiterAction("8", "viewed", NOW)], NOW) == 0


def test_note_never_dates_an_event_in_the_future(session, make_job):
    j = make_job(portal="naukri", portal_job_id="9")
    session.add(Application(job_id=j.id, status="interview"))
    session.commit()
    note_recruiter_actions(session, [RecruiterAction("9", "viewed", NOW + timedelta(hours=3))], NOW)
    assert session.scalars(select(ApplicationEvent.at)).one().replace(tzinfo=timezone.utc) == NOW


async def test_read_applies_reads_naukri_times_as_india_time(monkeypatch):
    import jobapp.timeutil as tu

    monkeypatch.setattr(tu, "local_tz", lambda: timezone.utc)  # the Mac set to another zone
    a, _ = adapter(monkeypatch, data=BODY)
    acts = await a.read_applies(NOW)
    assert acts[0].at == datetime(2026, 12, 13, 15, 30, tzinfo=timezone.utc)

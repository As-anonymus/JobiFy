from datetime import datetime, timedelta, timezone

import pytest
from helpers import NOW, FakeAdapter, no_sleep, posting
from sqlalchemy import select

from jobapp.apply_queue import ApplyQueue
from jobapp.models import AppSettings, ApplicationEvent, PortalState, Profile, ScanLog
from jobapp.scanner import run_scan

UTC = timezone.utc


async def test_scanlog_written_and_pruned(session, profile_row):
    session.add(ScanLog(portal="naukri", at=NOW - timedelta(days=31), stats={"seen": 1}))
    session.add(ScanLog(portal="naukri", at=NOW - timedelta(days=29), stats={"seen": 2}))
    session.commit()
    stats = await run_scan(session, FakeAdapter(postings=[posting("N1")]), NOW, no_sleep, no_sleep)
    logs = session.scalars(select(ScanLog).order_by(ScanLog.at)).all()
    assert [log.stats.get("seen") for log in logs[:1]] == [2] and len(logs) == 2
    assert logs[-1].portal == "naukri" and logs[-1].at == NOW and logs[-1].stats == stats
    # skipped scans write nothing
    session.get(AppSettings, 1).paused = True
    session.commit()
    await run_scan(session, FakeAdapter(postings=[]), NOW, no_sleep, no_sleep)
    assert len(session.scalars(select(ScanLog)).all()) == 2


async def test_paused_source_skips_scan_and_apply(session, profile_row, make_application):
    session.get(PortalState, "naukri").paused = True
    session.commit()
    adapter = FakeAdapter(postings=[posting("N1")])
    assert await run_scan(session, adapter, NOW, no_sleep, no_sleep) == {"skipped": "source_paused"}
    assert adapter.calls == 0 and session.scalars(select(ScanLog)).all() == []
    make_application(status="queued")
    assert ApplyQueue.wait_reason(session, "naukri") == "Paused"
    session.get(PortalState, "naukri").paused = False
    session.commit()
    assert ApplyQueue.wait_reason(session, "naukri") != "Paused"
    assert (await run_scan(session, adapter, NOW, no_sleep, no_sleep))["new"] == 1


def test_global_pause_overrides_source_resume(owner_client, session, make_application):
    make_application(status="queued")
    assert owner_client.post("/api/pause").status_code == 204
    assert owner_client.post("/api/portals/naukri/resume").status_code == 204
    session.expire_all()
    assert session.get(PortalState, "naukri").paused is False
    assert ApplyQueue.wait_reason(session, "naukri") == "Paused"
    assert session.get(AppSettings, 1).paused is True


def test_pause_routes_owner_only_and_404_unknown(client, owner_client, session):
    assert client.post("/api/portals/naukri/pause").status_code in (401, 403)
    for portal in ("naukri", "workday", "linkedin", "careers", "linkedin_posts"):
        assert owner_client.post(f"/api/portals/{portal}/pause").status_code == 204
        session.expire_all()
        assert session.get(PortalState, portal).paused is True
    assert owner_client.post("/api/portals/naukri/resume").status_code == 204
    home = owner_client.get("/api/home").json()["worker"]["portals"]
    assert {p["portal"]: p["paused"] for p in home}["naukri"] is False
    assert {p["portal"]: p["paused"] for p in home}["careers"] is True
    assert owner_client.post("/api/portals/nope/pause").status_code == 404
    assert owner_client.post("/api/portals/nope/resume").status_code == 404


def test_home_metrics_and_14_day_series_local_days(owner_client, make_application, time_machine):
    now = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)  # 15:30 IST
    time_machine.move_to(now)
    # 00:30 IST on Dec 11 is 19:00 UTC on Dec 10: counts on the IST day Dec 11 (last series slot)
    early = datetime(2026, 12, 10, 19, 0, tzinfo=UTC)
    make_application(status="applied", events=[("applied", early), ("replied", early)])
    make_application(status="interview", events=[("applied", now - timedelta(days=2)),
                                                 ("status_set", now - timedelta(days=1))])
    make_application(status="applied", events=[("applied", now - timedelta(days=9))])
    h = owner_client.get("/api/home").json()
    s = h["series"]
    assert all(len(v) == 14 for v in s.values())
    assert s["applied"][13] == 1 and s["applied"][11] == 1 and s["applied"][4] == 1 and sum(s["applied"]) == 3
    assert s["replies"][13] == 1 and sum(s["replies"]) == 1
    assert s["matches"][13] == 3  # created_at = now (frozen)
    m = h["metrics"]
    assert (m["total_applied"], m["interviews"], m["applied_7d"], m["replies_7d"], m["matches_7d"]) == (3, 1, 2, 1, 3)
    assert m["prev"]["applied_7d"] == 1 and m["prev"]["matches_7d"] == 0 and m["interviews_7d"] == 0


def test_today_scan_counts_null_before_first_scanlog(owner_client, session, time_machine):
    now = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
    time_machine.move_to(now)
    h = owner_client.get("/api/home").json()
    assert h["today"]["scanned"] is None and h["today"]["matched"] is None and h["last_synced_at"] is None
    session.add(ScanLog(portal="naukri", at=now - timedelta(hours=1), stats={"seen": 10, "new": 2}))
    session.add(ScanLog(portal="careers", at=now - timedelta(minutes=5), stats={"seen": 5, "new": 1}))
    session.add(ScanLog(portal="careers", at=now - timedelta(days=2), stats={"seen": 99, "new": 9}))
    session.commit()
    h = owner_client.get("/api/home").json()
    assert (h["today"]["scanned"], h["today"]["matched"]) == (15, 3)
    assert h["last_synced_at"].startswith("2026-12-11T09:55")


def test_activity_merges_events_and_scans_newest_first_limit(owner_client, session, make_application, time_machine):
    now = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
    time_machine.move_to(now)
    app = make_application(status="applied", title="Analyst", company="Globex", events=[
        ("matched", now - timedelta(hours=5)), ("applied", now - timedelta(hours=3)),
        ("status_set", now - timedelta(hours=1))])
    session.add(ScanLog(portal="naukri", at=now - timedelta(hours=2), stats={"seen": 9, "new": 12}))
    session.commit()
    items = owner_client.get("/api/activity").json()
    assert [i["kind"] for i in items] == ["status_set", "scan", "applied"]  # "matched" events are not activity
    assert items[2]["text"] == "Applied to Analyst at Globex" and items[2]["app_id"] == app.id
    assert items[1]["text"] == "Naukri scan: 12 new matches" and items[1]["app_id"] is None and items[1]["portal"] == "naukri"
    assert items[2]["portal"] == "naukri"
    assert len(owner_client.get("/api/activity?limit=2").json()) == 2
    assert owner_client.get("/api/activity?limit=101").status_code == 422
    assert owner_client.get("/api/activity?limit=100").status_code == 200


def test_analytics_cohort_rates_and_prev_period(owner_client, session, make_application, make_job, time_machine):
    now = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)  # Friday
    time_machine.move_to(now)
    d = lambda days: now - timedelta(days=days)  # noqa: E731
    # in range (4 weeks): 2 applied; one replied then reached interview later, the other nothing
    one = make_application(status="interview", events=[("applied", d(3)), ("replied", d(2))])
    session.add(ApplicationEvent(application_id=one.id, kind="status_set", source="owner", detail="interview", at=d(1)))
    ev = make_application(status="applied", events=[("applied", d(10))])
    session.add(ApplicationEvent(application_id=ev.id, kind="status_set", source="owner", detail="interview", at=d(1)))
    # prev window: 1 applied, replied
    make_application(status="applied", events=[("applied", d(35)), ("replied", d(34))])
    # applied before both windows
    make_application(status="applied", events=[("applied", d(200)), ("replied", d(1))])
    session.add(ScanLog(portal="naukri", at=d(2), stats={"seen": 40, "new": 3}))
    session.commit()
    r = owner_client.get("/api/analytics?weeks=4").json()
    assert r["weeks"] == 4 and len(r["per_week"]) == 4 and r["since_scanlog"] == "2026-12-09"
    assert r["rates"] == {"reply": 0.5, "interview": 1.0, "offer": 0.0}
    assert r["prev_rates"] == {"reply": 1.0, "interview": 0.0, "offer": 0.0}
    assert sum(w["applied"] for w in r["per_week"]) == 2 and sum(w["replies"] for w in r["per_week"]) == 2
    assert r["per_week"][-1]["week_start"] == "2026-12-07"
    naukri = next(s for s in r["sources"] if s["label"] == "Naukri")
    assert naukri["found"] == 40 and naukri["applied"] == 2 and naukri["replies"] == 1 and naukri["interviews"] == 2
    empty = owner_client.get("/api/analytics?weeks=12").json()
    assert empty["rates"]["reply"] is not None
    assert empty["since_scanlog"] == "2026-12-09"


def test_analytics_null_rates_without_applications(owner_client):
    r = owner_client.get("/api/analytics").json()
    assert r["rates"] == {"reply": None, "interview": None, "offer": None} and r["since_scanlog"] is None


def test_analytics_rejects_other_weeks(owner_client):
    for bad in ("0", "3", "8", "13", "x"):
        assert owner_client.get(f"/api/analytics?weeks={bad}").status_code == 422
    assert owner_client.get("/api/analytics?weeks=4").status_code == 200
    assert owner_client.get("/api/analytics?weeks=12").status_code == 200


def test_owner_name_fallback(owner_client, session):
    assert owner_client.get("/api/home").json()["owner_name"] == ""
    session.add(Profile(name="Jane Data Scientist"))
    session.commit()
    assert owner_client.get("/api/home").json()["owner_name"] == "Jane"
    body = {"daily_mail_cap": 15, "tailor_enabled": False, "owner_name": " Adi "}
    assert owner_client.put("/api/settings/app", json=body).json()["owner_name"] == "Adi"
    assert owner_client.get("/api/settings/app").json()["owner_name"] == "Adi"
    assert owner_client.get("/api/home").json()["owner_name"] == "Adi"
    # omitted: unchanged
    owner_client.put("/api/settings/app", json={"daily_mail_cap": 15, "tailor_enabled": False})
    assert owner_client.get("/api/settings/app").json()["owner_name"] == "Adi"


def test_analytics_prev_window_equals_current_window_length(owner_client, make_application, time_machine):
    now = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)  # Wednesday: current window = Mon Nov 16 .. Wed Dec 9 (24 days, weeks=4)
    time_machine.move_to(now)
    # 25 days back is inside a naive 28-day previous window but outside the equal-length (24-day) one? No:
    # equal-length prev = 24 days before Nov 16 00:00 IST; Oct 23 and later. 26 days before Nov 16 is out.
    in_prev = datetime(2026, 11, 15, 10, 0, tzinfo=UTC)   # 1 day before the window: in prev
    too_old = datetime(2026, 10, 20, 10, 0, tzinfo=UTC)   # 27 days before the window: out of an equal-length prev
    make_application(status="applied", events=[("applied", in_prev)])
    make_application(status="applied", events=[("applied", too_old), ("replied", too_old)])
    r = owner_client.get("/api/analytics?weeks=4").json()
    assert r["prev_rates"]["reply"] == 0.0


def test_analytics_per_week_counts_first_applied_only(owner_client, make_application, time_machine):
    now = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
    time_machine.move_to(now)
    make_application(status="applied", events=[("applied", now - timedelta(days=1)), ("applied", now - timedelta(hours=2))])
    r = owner_client.get("/api/analytics?weeks=4").json()
    assert sum(w["applied"] for w in r["per_week"]) == 1


def test_activity_tie_break_uses_numeric_id(owner_client, session, make_application, time_machine):
    now = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
    time_machine.move_to(now)
    app = make_application(status="applied")
    for _ in range(10):
        session.add(ApplicationEvent(application_id=app.id, kind="applied", source="naukri", at=now))
    session.commit()
    ids = [i["id"] for i in owner_client.get("/api/activity").json()]
    nums = [int(i[1:]) for i in ids]
    assert nums == sorted(nums, reverse=True) and len(nums) == 10


async def test_budget_skipped_run_writes_no_scanlog(session, profile_row):
    from jobapp.apify import BudgetSkip

    session.add(Profile(name="Second", keywords=["python"]))
    session.commit()

    class Skipping(FakeAdapter):
        async def discover(self, spec):
            if self.calls:
                raise BudgetSkip("over budget")
            self.calls += 1
            return [posting("N1")]

    res = await run_scan(session, Skipping(), NOW, no_sleep, no_sleep)
    assert res.get("skipped") == "over budget" and session.scalars(select(ScanLog)).all() == []


def test_analytics_by_keyword_and_company_tag(owner_client, session, make_application, time_machine, monkeypatch):
    import jobapp.api.analytics as an

    now = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
    time_machine.move_to(now)
    tags = {"Acme": ["MNC", "Fortune 500"], "Tiny": []}
    monkeypatch.setattr(an, "company_summary", lambda s, name: {"tags": tags.get(name, [])})
    a = make_application(status="interview", company="Acme", events=[("applied", now - timedelta(days=3)),
                                                                     ("replied", now - timedelta(days=2))])
    session.add(ApplicationEvent(application_id=a.id, kind="status_set", source="owner", detail="interview",
                                 at=now - timedelta(days=1)))
    a.matched_keywords = ["Python", "Spark"]
    b = make_application(status="applied", company="Tiny", events=[("applied", now - timedelta(days=4))])
    b.matched_keywords = ["python"]
    make_application(status="matched", company="Acme").matched_keywords = ["Python"]  # never applied
    session.commit()
    r = owner_client.get("/api/analytics?weeks=4").json()
    assert r["keywords"] == [
        {"label": "Python", "applied": 2, "replies": 1, "interviews": 1},
        {"label": "Spark", "applied": 1, "replies": 1, "interviews": 1},
    ]
    assert r["company_tags"] == [
        {"label": "Fortune 500", "applied": 1, "replies": 1, "interviews": 1},
        {"label": "MNC", "applied": 1, "replies": 1, "interviews": 1},
        {"label": "No tag", "applied": 1, "replies": 0, "interviews": 0},
    ]

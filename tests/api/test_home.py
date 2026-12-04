from datetime import datetime, timedelta, timezone


def test_home_counts_today_in_kolkata(owner_client, make_application, time_machine):
    time_machine.move_to(datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc))
    make_application(status="applied", events=[("applied", datetime(2026, 12, 4, 9, 0, tzinfo=timezone.utc))])
    make_application(status="applied", events=[("applied", datetime(2026, 12, 3, 18, 0, tzinfo=timezone.utc))])  # 23:30 IST Dec 3
    make_application(status="matched")
    h = owner_client.get("/api/home").json()
    assert h["today"]["applied"] == 1 and h["today"]["needs_review"] == 1
    assert h["worker"]["portals"][0]["portal"] == "naukri" and h["worker"]["portals"][0]["daily_apply_cap"] == 25
    assert [p["portal"] for p in h["worker"]["portals"]] == ["naukri"]
    assert h["worker"]["paused"] is False and h["worker"]["portals"][0]["applied_today"] == 1


def test_home_mail_replies_and_needs_you(owner_client, make_application, time_machine):
    now = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
    time_machine.move_to(now)
    make_application(status="applied", events=[("mail_sent", now), ("replied", now)])
    f = make_application(status="failed", updated_at=now)
    n = make_application(status="needs_answer", updated_at=now - timedelta(hours=1))
    make_application(status="matched")
    h = owner_client.get("/api/home").json()
    assert h["today"]["mails_sent"] == 1 and h["today"]["replies"] == 1 and h["today"]["needs_review"] == 2
    assert [c["id"] for c in h["needs_you"]] == [f.id, n.id]


def test_home_needs_you_capped_at_ten(owner_client, make_application):
    for _ in range(12):
        make_application(status="failed")
    assert len(owner_client.get("/api/home").json()["needs_you"]) == 10

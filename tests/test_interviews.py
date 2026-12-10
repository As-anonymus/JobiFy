from datetime import datetime, timedelta, timezone

from jobapp.timeutil import now_utc

FUTURE = lambda days: (now_utc() + timedelta(days=days)).replace(microsecond=0)  # noqa: E731


def _put(client, app_id, at, note=None):
    return client.put(f"/api/applications/{app_id}/interview", json={"interview_at": at, "note": note})


def test_put_requires_interview_status(owner_client, make_application):
    app = make_application(status="applied")
    assert _put(owner_client, app.id, FUTURE(2).isoformat()).status_code == 409


def test_put_sets_and_clears_and_returns_card(owner_client, make_application):
    app = make_application(status="interview")
    r = _put(owner_client, app.id, FUTURE(2).isoformat(), "  Round 1  ")
    body = r.json()
    assert r.status_code == 200 and body["id"] == app.id and body["interview_note"] == "Round 1"
    assert body["interview_at"].startswith(FUTURE(2).strftime("%Y-%m-%d"))
    cleared = _put(owner_client, app.id, None, None).json()
    assert cleared["interview_at"] is None and cleared["interview_note"] is None
    assert owner_client.get(f"/api/applications/{app.id}").json()["interview_at"] is None


def test_naive_time_is_local_and_stored_utc(owner_client, make_application):
    app = make_application(status="interview")
    at = (datetime.now() + timedelta(days=3)).strftime("%Y-%m-%dT10:00:00")
    body = _put(owner_client, app.id, at).json()
    got = datetime.fromisoformat(body["interview_at"].replace("Z", "+00:00"))
    assert got.utcoffset() == timedelta(0) and (got.hour, got.minute) == (4, 30)  # 10:00 IST


def test_unknown_application_404(owner_client):
    assert _put(owner_client, 999, None).status_code == 404


def test_home_upcoming_future_only_ascending_max_five(owner_client, make_application, session):
    for days in (5, 1, 3, 20, 2, 4, 6):
        a = make_application(status="interview", company=f"Co{days}")
        a.interview_at = FUTURE(days)
        a.interview_note = f"n{days}"
    past = make_application(status="interview", company="Past")
    past.interview_at = FUTURE(-1)
    wrong = make_application(status="rejected", company="Wrong")
    wrong.interview_at = FUTURE(1)
    make_application(status="interview", company="NoDate")
    session.commit()
    up = owner_client.get("/api/home").json()["upcoming"]
    assert [u["company"] for u in up] == ["Co1", "Co2", "Co3", "Co4", "Co5"]
    assert set(up[0]) == {"app_id", "company", "title", "interview_at", "note"} and up[0]["note"] == "n1"

from datetime import datetime, timedelta, timezone


def test_review_sorted_by_score(owner_client, make_application):
    make_application(status="matched", score=60); make_application(status="matched", score=92); make_application(status="applied")
    r = owner_client.get("/api/review").json()
    assert [c["score"] for c in r["ready"]] == [92, 60] and r["needs_answer"] == []


def test_review_ties_by_posted_at_and_card_fields(owner_client, make_application, profile_row):
    old = datetime(2026, 12, 1, tzinfo=timezone.utc)
    make_application(score=70, title="Old", posted_at=old)
    make_application(score=70, title="New", posted_at=old + timedelta(days=2), profile=profile_row)
    make_application(status="needs_answer", score=10)
    r = owner_client.get("/api/review").json()
    assert [c["job"]["title"] for c in r["ready"]] == ["New", "Old"]
    assert len(r["needs_answer"]) == 1
    first = r["ready"][0]
    assert first["profile_name"] == profile_row.name and r["ready"][1]["profile_name"] is None
    assert {"external_url", "external_kind", "emails", "posted_at"} <= set(first["job"])


def test_skip_then_conflict(owner_client, make_application):
    a = make_application(status="matched")
    assert owner_client.post(f"/api/applications/{a.id}/skip").json()["status"] == "skipped"
    assert owner_client.post(f"/api/applications/{a.id}/skip").status_code == 409
    assert owner_client.post("/api/applications/9999/skip").status_code == 404


def test_mark_applied_adds_event_and_chip(owner_client, make_application):
    a = make_application(status="matched")
    card = owner_client.post(f"/api/applications/{a.id}/mark-applied").json()
    assert card["status"] == "applied" and card["chips"] == ["applied"]
    detail = owner_client.get(f"/api/applications/{a.id}").json()
    assert detail["events"][0]["kind"] == "applied" and detail["events"][0]["source"] == "manual"


def test_mark_applied_from_failed_not_from_applied(owner_client, make_application):
    f = make_application(status="failed")
    assert owner_client.post(f"/api/applications/{f.id}/mark-applied").status_code == 200
    assert owner_client.post(f"/api/applications/{f.id}/mark-applied").status_code == 409


def test_outcome_requires_applied(owner_client, make_application):
    a = make_application(status="matched")
    assert owner_client.post(f"/api/applications/{a.id}/status", json={"status": "interview"}).status_code == 409


def test_outcome_from_applied_and_bumps_updated_at(owner_client, make_application, time_machine):
    time_machine.move_to(datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc))
    a = make_application(status="applied", updated_at=datetime(2026, 12, 1, tzinfo=timezone.utc))
    card = owner_client.post(f"/api/applications/{a.id}/status", json={"status": "interview"}).json()
    assert card["status"] == "interview" and card["chips"] == ["interview"]
    assert card["updated_at"].startswith("2026-12-04T10:00")
    assert owner_client.post(f"/api/applications/{a.id}/status", json={"status": "offer"}).json()["status"] == "offer"
    ev = owner_client.get(f"/api/applications/{a.id}").json()["events"][0]
    assert ev["kind"] == "status_set" and ev["detail"] == "offer"
    assert owner_client.post(f"/api/applications/{a.id}/status", json={"status": "applied"}).status_code == 422


def test_tracker_excludes_review_and_skipped_and_searches(owner_client, make_application):
    make_application(status="matched"); make_application(status="skipped")
    make_application(status="applied", title="Data Scientist", company="Orbit")
    make_application(status="applied", title="ML Engineer", company="PayKart")
    r = owner_client.get("/api/applications", params={"q": "orbit"}).json()
    assert [i["job"]["company"] for i in r["items"]] == ["Orbit"] and r["counts"]["all"] == 2


def test_tracker_filters_counts_and_order(owner_client, make_application):
    t = datetime(2026, 12, 4, tzinfo=timezone.utc)
    a = make_application(status="applied", events=[("replied_probable", t)], updated_at=t)
    b = make_application(status="interview", events=[("replied", t)], updated_at=t + timedelta(hours=1))
    c = make_application(status="failed", updated_at=t + timedelta(hours=2))
    make_application(status="applied", updated_at=t - timedelta(hours=1))
    r = owner_client.get("/api/applications").json()
    assert r["counts"] == {"all": 4, "replied": 2, "interview": 1, "failed": 1}
    assert [i["id"] for i in r["items"]][:3] == [c.id, b.id, a.id]
    r = owner_client.get("/api/applications", params={"filter": "replied", "q": "nomatch"}).json()
    assert r["items"] == [] and r["counts"]["replied"] == 2
    ids = lambda f: [i["id"] for i in owner_client.get("/api/applications", params={"filter": f}).json()["items"]]
    assert ids("replied") == [b.id, a.id] and ids("interview") == [b.id] and ids("failed") == [c.id]
    assert owner_client.get("/api/applications", params={"filter": "bogus"}).status_code == 422


def test_detail_events_newest_first_and_404(owner_client, make_application):
    t = datetime(2026, 12, 4, tzinfo=timezone.utc)
    a = make_application(status="applied", events=[("applied", t), ("viewed", t + timedelta(hours=1))])
    d = owner_client.get(f"/api/applications/{a.id}").json()
    assert [e["kind"] for e in d["events"]] == ["viewed", "applied"] and d["chips"] == ["applied", "viewed"]
    assert owner_client.get("/api/applications/9999").status_code == 404


def test_owner_only(client):
    for path in ("/api/review", "/api/applications", "/api/applications/1", "/api/home"):
        assert client.get(path).status_code in (401, 403)

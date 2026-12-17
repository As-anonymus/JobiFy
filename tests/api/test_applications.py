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


def test_a_queued_job_can_be_skipped_and_undo_puts_it_back_in_the_queue(owner_client, make_application):
    a = make_application(status="queued")
    assert owner_client.post(f"/api/applications/{a.id}/skip").json()["status"] == "skipped"
    assert owner_client.post(f"/api/applications/{a.id}/unskip").json()["status"] == "queued"


def test_a_job_the_robot_is_applying_to_cannot_be_skipped(owner_client, make_application):
    a = make_application(status="applying")
    assert owner_client.post(f"/api/applications/{a.id}/skip").status_code == 409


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
    assert owner_client.post(f"/api/applications/{a.id}/status", json={"status": "bogus"}).status_code == 422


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
    assert d["description"] == "desc"  # the job's description, for the details page
    assert owner_client.get("/api/applications/9999").status_code == 404


def test_description_on_detail_only(owner_client, make_application):
    a = make_application(status="matched")
    assert owner_client.get(f"/api/applications/{a.id}").json()["description"] == "desc"
    assert "description" not in owner_client.get("/api/review").json()["ready"][0]


def test_owner_only(client):
    for path in ("/api/review", "/api/applications", "/api/applications/1", "/api/home"):
        assert client.get(path).status_code in (401, 403)


class FakeQueue:
    def __init__(self):
        self.kicked = []

    def kick(self, portal, now=False):
        self.kicked.append(portal)
        self.now = now

    async def stop(self):
        pass


def test_one_tap_apply_queues_with_priority_and_kicks(owner_client, make_application, session):
    q = owner_client.app.state.apply_queue = FakeQueue()
    a = make_application(status="matched")
    card = owner_client.post(f"/api/applications/{a.id}/apply").json()
    assert card["status"] == "queued" and "queued" in card["chips"]
    session.refresh(a)
    assert a.priority is True and q.kicked == ["naukri"]
    ev = owner_client.get(f"/api/applications/{a.id}").json()["events"][0]
    assert ev["kind"] == "queued" and ev["source"] == "owner"


def test_apply_external_is_409(owner_client, make_application, session):
    a = make_application(status="matched")
    a.job.external_kind = "other"
    session.commit()
    r = owner_client.post(f"/api/applications/{a.id}/apply")
    assert r.status_code == 409 and r.json()["detail"] == "Apply on company site"
    session.refresh(a)
    assert a.status == "matched" and a.priority is False


def test_apply_route_allows_workday_external_only(owner_client, make_application, session):
    q = owner_client.app.state.apply_queue = FakeQueue()
    w = make_application(status="matched")
    w.job.external_kind = "workday"
    o = make_application(status="matched")
    o.job.external_kind = "other"
    session.commit()
    r = owner_client.post(f"/api/applications/{w.id}/apply")
    assert r.status_code == 200 and r.json()["status"] == "queued"
    assert q.kicked == ["workday"]
    assert owner_client.post(f"/api/applications/{o.id}/apply").status_code == 409
    assert q.kicked == ["workday"]


def test_portal_label_values(owner_client, make_application, session):
    cases = [("naukri", None, "Naukri"), ("naukri", "workday", "Naukri \u2192 Workday"),
             ("naukri", "other", "Naukri \u2192 company site"), ("workday", None, "Workday")]
    ids = []
    for portal, kind, _ in cases:
        a = make_application(status="matched")
        a.job.portal, a.job.external_kind = portal, kind
        ids.append(a.id)
    session.commit()
    review = {c["id"]: c for c in owner_client.get("/api/review").json()["ready"]}
    for app_id, (_, _, label) in zip(ids, cases):
        assert review[app_id]["portal_label"] == label
        assert owner_client.get(f"/api/applications/{app_id}").json()["portal_label"] == label


def test_apply_from_failed_allowed(owner_client, make_application):
    a = make_application(status="failed")
    assert owner_client.post(f"/api/applications/{a.id}/apply").json()["status"] == "queued"
    assert owner_client.post(f"/api/applications/{a.id}/apply").status_code == 409


def test_apply_from_wrong_status_409_leaves_priority_unchanged(owner_client, make_application, session):
    a = make_application(status="applied")
    assert owner_client.post(f"/api/applications/{a.id}/apply").status_code == 409
    session.expire_all()
    assert a.priority is False and a.status == "applied"


def _needs_answer(make_application, session, questions):
    a = make_application(status="needs_answer")
    a.pending_questions = questions
    session.commit()
    return a


def test_answers_requeue_with_priority(owner_client, make_application, session):
    from jobapp.models import AnswerEntry

    q = owner_client.app.state.apply_queue = FakeQueue()
    a = _needs_answer(make_application, session,
                      [{"text": "Favourite colour?", "kind": "text", "options": []},
                       {"text": "Which tools?", "kind": "multi", "options": ["SQL", "Spark"]}])
    assert owner_client.get(f"/api/applications/{a.id}").json()["pending_questions"][1]["options"] == ["SQL", "Spark"]
    r = owner_client.post(f"/api/applications/{a.id}/answers", json={"answers": [
        {"question": "Favourite colour?", "answer": "Blue"},
        {"question": "Which tools?", "answer": ["SQL", "Spark"]}]})
    assert r.status_code == 200 and r.json()["status"] == "queued" and r.json()["pending_questions"] == []
    session.expire_all()
    assert a.priority is True and q.kicked == ["naukri"] and q.now is True  # applies at once, not after the gap
    answers = {e.answer for e in session.query(AnswerEntry)}
    assert "Blue" in answers and "SQL, Spark" in answers
    assert owner_client.get(f"/api/applications/{a.id}").json()["events"][0]["kind"] == "answered"


def test_answers_unknown_question_422(owner_client, make_application, session):
    a = _needs_answer(make_application, session, [{"text": "Favourite colour?", "kind": "text", "options": []}])
    r = owner_client.post(f"/api/applications/{a.id}/answers",
                          json={"answers": [{"question": "Other?", "answer": "x"}]})
    assert r.status_code == 422
    session.refresh(a)
    assert a.status == "needs_answer" and a.pending_questions


def test_answers_must_cover_every_pending_question(owner_client, make_application, session):
    a = _needs_answer(make_application, session,
                      [{"text": "Favourite colour?", "kind": "text", "options": []},
                       {"text": "Which tools?", "kind": "text", "options": []}])
    r = owner_client.post(f"/api/applications/{a.id}/answers",
                          json={"answers": [{"question": "Favourite colour?", "answer": "Blue"}]})
    assert r.status_code == 422
    session.expire_all()
    assert a.status == "needs_answer" and len(a.pending_questions) == 2 and a.priority is False


def test_screenshot_outside_data_dir_404(owner_client, make_application, session, tmp_path):
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"\x89PNG")
    a = make_application(status="failed")
    a.screenshot_path = str(outside)
    session.commit()
    assert owner_client.get(f"/api/applications/{a.id}/screenshot").status_code == 404


def test_screenshot_404_when_missing_and_served_when_present(owner_client, make_application, session, settings):
    a = make_application(status="failed")
    assert owner_client.get(f"/api/applications/{a.id}/screenshot").status_code == 404
    assert owner_client.get(f"/api/applications/{a.id}").json()["has_screenshot"] is False
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    png = settings.data_dir / "s.png"
    png.write_bytes(b"\x89PNG")
    a.screenshot_path = str(png)
    session.commit()
    r = owner_client.get(f"/api/applications/{a.id}/screenshot")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content == b"\x89PNG"


def test_answers_to_the_fixture_skill_questions_are_separate_entries_in_one_commit(
        owner_client, make_application, session):
    import json

    from sqlalchemy import event
    from sqlalchemy.orm import Session as OrmSession

    from helpers import FIXTURES
    from jobapp.answers import AnswerBank, Question
    from jobapp.models import AnswerEntry

    body = json.loads((FIXTURES / "naukri" / "apply" / "apply_chatbot.json").read_text())["body"]
    texts = [item["questionName"] for item in body["jobs"][0]["questionnaire"]]
    owner_client.app.state.apply_queue = FakeQueue()
    a = _needs_answer(make_application, session, [{"text": t, "kind": "text", "options": []} for t in texts])
    commits = []
    listener = lambda s: commits.append(s)  # noqa: E731
    event.listen(OrmSession, "after_commit", listener)
    try:
        r = owner_client.post(f"/api/applications/{a.id}/answers", json={"answers": [
            {"question": t, "answer": v} for t, v in zip(texts, ["3", "2", "1"])]})
    finally:
        event.remove(OrmSession, "after_commit", listener)
    assert r.status_code == 200 and r.json()["status"] == "queued"
    assert len(commits) == 1
    session.expire_all()
    entries = session.query(AnswerEntry).filter(AnswerEntry.label.in_(texts)).all()
    assert len(entries) == 3
    bank = AnswerBank(session.query(AnswerEntry).all())
    assert [bank.resolve(Question(t)).value for t in texts] == ["3", "2", "1"]
    assert bank.resolve(Question("How many years of experience do you have in Kubernetes?")) is None


def test_invite_fields_in_card_and_detail(owner_client, make_application, session):
    a = make_application(status="matched")
    plain = make_application(status="matched")
    a.job.invite_kind, a.job.invite_source = "mail", "nvite"
    a.job.invite_message, a.job.invite_reply_to = "Please reply", "hr@x.com"
    a.job.invite_mail_id = "secret-id"
    session.commit()
    ready = {c["id"]: c for c in owner_client.get("/api/review").json()["ready"]}
    assert ready[a.id]["invite"] == {"kind": "mail", "source": "nvite", "form_url": None,
                                     "message": "Please reply", "reply_to": "hr@x.com"}
    assert ready[plain.id]["invite"] is None
    d = owner_client.get(f"/api/applications/{a.id}").json()
    assert d["invite"]["kind"] == "mail" and "secret-id" not in str(d)


import pytest


@pytest.mark.parametrize("kind,msg", [("form", "Fill the recruiter's form"), ("mail", "Reply to the recruiter by email")])
def test_form_mail_invites_cannot_be_queued(owner_client, make_application, session, kind, msg):
    a = make_application(status="matched")
    n = make_application(status="needs_answer")
    n.pending_questions = [{"text": "Q?", "kind": "text", "options": []}]
    for x in (a, n):
        x.job.invite_kind = kind
    session.commit()
    r = owner_client.post(f"/api/applications/{a.id}/apply")
    assert r.status_code == 409 and r.json()["detail"] == msg
    r = owner_client.post(f"/api/applications/{n.id}/answers", json={"answers": [{"question": "Q?", "answer": "x"}]})
    assert r.status_code == 409 and r.json()["detail"] == msg


def test_direct_invite_still_queues(owner_client, make_application, session):
    a = make_application(status="matched")
    a.job.invite_kind = "direct"
    session.commit()
    assert owner_client.post(f"/api/applications/{a.id}/apply").json()["status"] == "queued"


def test_date_answers_are_saved_as_iso_with_their_granularity(owner_client, make_application, session):
    """Round 7: a site's date field is asked as a date; the phone sends ISO of the widget's granularity."""
    from jobapp.models import AnswerEntry

    owner_client.app.state.apply_queue = FakeQueue()
    qs = [{"text": "Work Experience — From", "kind": "date", "options": ["month"]},
          {"text": "Education — To", "kind": "date", "options": ["year"]}]
    a = _needs_answer(make_application, session, qs)
    assert owner_client.get(f"/api/applications/{a.id}").json()["pending_questions"] == qs
    r = owner_client.post(f"/api/applications/{a.id}/answers", json={"answers": [
        {"question": "Work Experience — From", "answer": "2023-07"},
        {"question": "Education — To", "answer": "2015"}]})
    assert r.status_code == 200
    saved = {e.label: (e.answer, e.kind) for e in session.query(AnswerEntry)}
    assert saved["Work Experience — From"] == ("2023-07", "month") and saved["Education — To"] == ("2015", "year")


@pytest.mark.parametrize("answer", ["7 July 2023", "2023-07-07", "07/2023", ""])
def test_date_answer_in_the_wrong_shape_is_422(owner_client, make_application, session, answer):
    owner_client.app.state.apply_queue = FakeQueue()
    a = _needs_answer(make_application, session, [{"text": "Work Experience — From", "kind": "date",
                                                    "options": ["month"]}])
    r = owner_client.post(f"/api/applications/{a.id}/answers",
                          json={"answers": [{"question": "Work Experience — From", "answer": answer}]})
    assert r.status_code == 422


def test_card_shows_found_via_label(owner_client, make_application, session):
    reco = make_application(status="matched")
    legacy = make_application(status="matched")
    reco.job.found_via, legacy.job.found_via = "reco_handpicked", None
    session.commit()
    ready = {c["id"]: c for c in owner_client.get("/api/review").json()["ready"]}
    assert ready[reco.id]["found_via"] == "reco_handpicked" and ready[reco.id]["found_label"] == "Handpicked"
    assert ready[legacy.id]["found_via"] == "search" and ready[legacy.id]["found_label"] == "Search"
    d = owner_client.get(f"/api/applications/{reco.id}").json()
    assert d["found_via"] == "reco_handpicked" and d["found_label"] == "Handpicked"


def test_found_via_labels():
    from jobapp.portals.base import found_via_label

    assert {k: found_via_label(k) for k in (None, "search", "invite", "reco_apply", "reco_handpicked", "reco_profile",
                                            "reco_preference", "reco_similar", "reco_other")} == {
        None: "Search", "search": "Search", "invite": "Invite", "reco_apply": "Based on applies",
        "reco_handpicked": "Handpicked", "reco_profile": "Profile match", "reco_preference": "Preferences match",
        "reco_similar": "You might like", "reco_other": "Recommended"}


def _add_event(session, app, kind, source, at):
    from jobapp.models import ApplicationEvent
    session.add(ApplicationEvent(application_id=app.id, kind=kind, source=source, at=at))
    session.commit()


def test_review_includes_recent_skipped_newest_first(owner_client, session, make_application):
    t = datetime(2026, 12, 4, tzinfo=timezone.utc)
    a = make_application(status="skipped", updated_at=t)
    b = make_application(status="skipped", updated_at=t + timedelta(hours=1))
    a.last_error = "Below threshold"
    a.updated_at = t
    session.commit()
    make_application(status="matched")
    r = owner_client.get("/api/review").json()
    assert [c["id"] for c in r["skipped"]] == [b.id, a.id]
    assert r["skipped"][1]["last_error"] == "Below threshold"
    for _ in range(55):
        make_application(status="skipped", updated_at=t - timedelta(days=1))
    assert len(owner_client.get("/api/review").json()["skipped"]) == 50


def test_unskip_only_recent_owner_skip(owner_client, session, make_application, time_machine):
    now = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
    time_machine.move_to(now)
    ok = make_application(status="skipped")
    _add_event(session, ok, "skipped", "owner", now - timedelta(minutes=9))
    c = owner_client.post(f"/api/applications/{ok.id}/unskip")
    assert c.status_code == 200 and c.json()["status"] == "matched"
    ev = owner_client.get(f"/api/applications/{ok.id}").json()["events"][0]
    assert ev["kind"] == "unskipped" and ev["source"] == "owner"

    old = make_application(status="skipped")
    _add_event(session, old, "skipped", "owner", now - timedelta(minutes=11))
    r = owner_client.post(f"/api/applications/{old.id}/unskip")
    assert r.status_code == 409 and r.json()["detail"] == "Can't undo"

    sysk = make_application(status="skipped")
    _add_event(session, sysk, "skipped", "system", now - timedelta(minutes=1))
    assert owner_client.post(f"/api/applications/{sysk.id}/unskip").status_code == 409

    matched = make_application(status="matched")
    _add_event(session, matched, "skipped", "owner", now - timedelta(minutes=1))
    assert owner_client.post(f"/api/applications/{matched.id}/unskip").status_code == 409
    assert owner_client.post("/api/applications/9999/unskip").status_code == 404


def test_unskip_restores_needs_answer_when_questions_pending(owner_client, session, make_application, time_machine):
    now = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
    time_machine.move_to(now)
    asked = make_application(status="skipped")
    asked.pending_questions = [{"text": "Notice period?", "kind": "text", "options": []}]
    session.commit()
    _add_event(session, asked, "skipped", "owner", now - timedelta(minutes=1))
    c = owner_client.post(f"/api/applications/{asked.id}/unskip").json()
    assert c["status"] == "needs_answer" and c["pending_questions"][0]["text"] == "Notice period?"

    plain = make_application(status="skipped")
    plain.pending_questions = []
    session.commit()
    _add_event(session, plain, "skipped", "owner", now - timedelta(minutes=1))
    assert owner_client.post(f"/api/applications/{plain.id}/unskip").json()["status"] == "matched"


def test_card_job_carries_skills(owner_client, session, make_application):
    a = make_application(status="matched")
    a.job.skills = ["Kubernetes", "Go"]
    session.commit()
    job = owner_client.get("/api/review").json()["ready"][0]["job"]
    assert job["skills"] == ["Kubernetes", "Go"]
    no_skills = make_application(status="needs_answer")
    no_skills.job.skills = None
    session.commit()
    assert owner_client.get("/api/review").json()["needs_answer"][0]["job"]["skills"] == []


def test_status_back_to_applied_only_from_outcomes(owner_client, make_application):
    for s in ("interview", "rejected", "offer"):
        a = make_application(status=s)
        r = owner_client.post(f"/api/applications/{a.id}/status", json={"status": "applied"})
        assert r.status_code == 200 and r.json()["status"] == "applied"
    for s in ("applied", "matched", "failed"):
        a = make_application(status=s)
        assert owner_client.post(f"/api/applications/{a.id}/status", json={"status": "applied"}).status_code == 409


def test_new_endpoints_owner_only(client):
    assert client.post("/api/applications/1/unskip").status_code in (401, 403)
    assert client.post("/api/applications/1/status", json={"status": "applied"}).status_code in (401, 403)


def test_card_has_applied_at_and_last_event(owner_client, make_application):
    t = datetime(2026, 12, 4, tzinfo=timezone.utc)
    a = make_application(status="applied", events=[
        ("applied", t), ("viewed", t + timedelta(hours=2)), ("mail_sent", t + timedelta(hours=1)),
    ])
    b = make_application(status="queued")
    items = {i["id"]: i for i in owner_client.get("/api/applications").json()["items"]}
    assert items[a.id]["applied_at"].startswith("2026-12-04T00:00")
    last = items[a.id]["last_event"]
    assert last["kind"] == "viewed" and last["at"].startswith("2026-12-04T02:00")
    assert items[b.id]["applied_at"] is None and items[b.id]["last_event"] is None


def test_apply_refuses_linkedin_job_off_linkedin(owner_client, make_application, session):
    q = owner_client.app.state.apply_queue = FakeQueue()
    a = make_application(status="matched")
    a.job.portal, a.job.external_kind = "linkedin", None  # a source job with no LinkedIn link
    b = make_application(status="matched")
    b.job.portal, b.job.external_kind, b.job.external_url = "linkedin", "other", "https://example.com/jobs/1"
    session.commit()
    for app in (a, b):
        r = owner_client.post(f"/api/applications/{app.id}/apply")
        assert r.status_code == 409 and r.json()["detail"] == "Apply on company site"
        session.refresh(app)
        assert app.status == "matched" and app.priority is False
    assert q.kicked == []


def test_apply_queues_linkedin_easy_apply_candidate(owner_client, make_application, session):
    q = owner_client.app.state.apply_queue = FakeQueue()
    easy = make_application(status="matched")
    easy.job.portal, easy.job.external_kind = "linkedin", "other"
    easy.job.external_url = "https://www.linkedin.com/jobs/view/1"
    session.commit()
    r = owner_client.post(f"/api/applications/{easy.id}/apply")
    assert r.status_code == 200 and r.json()["status"] == "queued"
    assert q.kicked == ["linkedin"]


def test_apply_refuses_retry_after_unconfirmed_submit(owner_client, make_application, session):
    from jobapp.portals.base import SUBMIT_UNCONFIRMED
    q = owner_client.app.state.apply_queue = FakeQueue()
    a = make_application(status="failed")
    a.job.portal, a.job.external_kind = "linkedin", "other"
    a.job.external_url = "https://www.linkedin.com/jobs/view/2"
    a.last_error = SUBMIT_UNCONFIRMED
    session.commit()
    r = owner_client.post(f"/api/applications/{a.id}/apply")
    assert r.status_code == 409 and "Applied jobs" in r.json()["detail"]
    assert q.kicked == []


def test_card_flags_unchecked_linkedin_easy_apply(owner_client, make_application, session):
    from datetime import datetime, timezone
    unchecked, checked, company = (make_application(status="matched") for _ in range(3))
    for app in (unchecked, checked, company):
        app.job.portal, app.job.external_kind = "linkedin", "other"
        app.job.external_url = "https://www.linkedin.com/jobs/view/1"
    checked.job.link_checked_at = datetime(2026, 12, 11, tzinfo=timezone.utc)
    company.job.external_url = "https://careers.example.com/j/1"
    session.commit()
    ready = {c["id"]: c for c in owner_client.get("/api/review").json()["ready"]}
    assert ready[unchecked.id]["linkedin_unchecked"] is True
    assert ready[checked.id]["linkedin_unchecked"] is False
    assert ready[company.id]["linkedin_unchecked"] is False


def test_review_card_shows_fit_and_missing_skills(owner_client, session, make_application, monkeypatch):
    import jobapp.fit as fit

    monkeypatch.setattr(fit, "default_resume_text", lambda session: "Python and Spark pipelines")
    a = make_application(status="matched")
    a.job.skills, a.job.description = ["Python", "PySpark", "Kubernetes"], "Plus Airflow."
    session.commit()
    done = make_application(status="applied")
    r = owner_client.get("/api/review").json()
    assert r["ready"][0]["fit"] == 50 and r["ready"][0]["missing_skills"] == ["Kubernetes", "Airflow"]
    tracker_card = owner_client.get(f"/api/applications/{done.id}").json()
    assert tracker_card["fit"] is None and tracker_card["missing_skills"] == []


def test_review_reads_the_resume_once_per_request(owner_client, session, make_application, monkeypatch):
    import jobapp.fit as fit

    calls = []
    monkeypatch.setattr(fit, "default_resume_text", lambda s: calls.append(1) or "Python")
    for _ in range(3):
        make_application(status="matched").job.skills = ["Python"]
    session.commit()
    r = owner_client.get("/api/review").json()
    assert [c["fit"] for c in r["ready"]] == [100, 100, 100] and len(calls) == 1


def test_the_owners_apply_clears_a_quiet_retrys_wait_and_count(owner_client, session, make_application):
    from datetime import timedelta
    from jobapp.models import Application
    from jobapp.timeutil import now_utc
    a = make_application(status="failed")
    a.auto_retries, a.retry_at = 2, now_utc() + timedelta(minutes=30)
    session.commit()
    assert owner_client.post(f"/api/applications/{a.id}/apply").status_code == 200
    session.expire_all()
    row = session.get(Application, a.id)
    assert (row.status, row.auto_retries, row.retry_at) == ("queued", 0, None)


def test_tracker_says_where_each_queued_job_stands(owner_client, make_application, session, monkeypatch):
    from jobapp import apply_queue
    from jobapp.models import PortalState
    from jobapp.timeutil import now_utc

    monkeypatch.setattr(apply_queue, "is_active", lambda ps, now: True)
    now = now_utc()
    running = make_application(status="applying")
    first = make_application(status="queued", score=90)
    second = make_application(status="queued", score=60)
    later = make_application(status="queued", score=99)
    later.retry_at, later.last_error = now + timedelta(minutes=10), "Page did not load"
    state = session.get(PortalState, "naukri") or PortalState(portal="naukri")
    state.health, state.next_apply_at = "ok", now + timedelta(minutes=3)
    session.add(state)
    session.commit()

    items = {i["id"]: i for i in owner_client.get("/api/applications").json()["items"]}
    assert items[running.id]["queue"]["state"] == "applying"
    assert items[first.id]["queue"]["state"] == "next" and items[first.id]["queue"]["position"] == 1
    assert items[first.id]["queue"]["at"] is not None and items[first.id]["queue"]["site"] == "Naukri"
    assert items[second.id]["queue"]["position"] == 2 and items[second.id]["queue"]["at"] is None
    assert items[later.id]["queue"]["state"] == "retry" and items[later.id]["queue"]["at"] is not None

    state = session.get(PortalState, "naukri")
    state.health, state.last_error = "error", "Stopped after 3 failures in a row: form changed"
    session.commit()
    items = {i["id"]: i for i in owner_client.get("/api/applications").json()["items"]}
    held = items[second.id]["queue"]
    assert held["state"] == "hold" and held["note"].startswith("Stopped after 3 failures")
    assert held["note"].endswith("Tap Resume on Home")
    assert items[running.id]["queue"]["state"] == "applying"


def test_tracker_queue_line_only_on_queued_and_applying_jobs(owner_client, make_application):
    done = make_application(status="applied")
    failed = make_application(status="failed")
    items = {i["id"]: i for i in owner_client.get("/api/applications").json()["items"]}
    assert items[done.id]["queue"] is None and items[failed.id]["queue"] is None


def test_skip_all_skips_every_job_of_that_status_only(owner_client, make_application):
    failed = [make_application(status="failed") for _ in range(3)]
    needs = make_application(status="needs_answer")
    queued = make_application(status="queued")
    r = owner_client.post("/api/applications/skip-all", json={"status": "failed"})
    assert r.status_code == 200 and r.json() == {"skipped": 3}
    for a in failed:
        assert owner_client.get(f"/api/applications/{a.id}").json()["status"] == "skipped"
    assert owner_client.get(f"/api/applications/{needs.id}").json()["status"] == "needs_answer"
    assert owner_client.get(f"/api/applications/{queued.id}").json()["status"] == "queued"
    assert owner_client.post("/api/applications/skip-all", json={"status": "needs_answer"}).json() == {"skipped": 1}
    assert owner_client.post("/api/applications/skip-all", json={"status": "queued"}).status_code == 422

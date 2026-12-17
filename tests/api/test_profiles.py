VALID = {"name": "Data Scientist · Pune", "keywords": ["Data Scientist", "Machine Learning", "GenAI"],
         "block_words": ["Sales", "Intern"], "locations": ["Pune", "Remote"], "work_modes": ["hybrid", "remote"],
         "job_types": ["full_time"], "company_types": ["product", "startup"], "exp_min": 2, "exp_max": 5,
         "skip_companies": ["Initech Global"]}


def test_create_and_list(owner_client):
    r = owner_client.post("/api/profiles", json=VALID)
    assert r.status_code == 201 and r.json()["posted_within_days"] == 3 and r.json()["auto_apply"] is False
    assert [p["name"] for p in owner_client.get("/api/profiles").json()] == ["Data Scientist · Pune"]


def test_rejects_empty_keywords(owner_client):
    assert owner_client.post("/api/profiles", json={**VALID, "keywords": [" "]}).status_code == 422


def test_rejects_bad_exp_range(owner_client):
    assert owner_client.post("/api/profiles", json={**VALID, "exp_min": 6, "exp_max": 2}).status_code == 422


def test_rejects_unknown_work_mode(owner_client):
    assert owner_client.post("/api/profiles", json={**VALID, "work_modes": ["moon"]}).status_code == 422


def test_rejects_bad_ranges_and_portals(owner_client):
    for bad in ({"posted_within_days": 0}, {"posted_within_days": 31}, {"min_score": 101},
                {"job_types": ["gig"]}, {"name": "  "}, {"portal_auto_apply": {"foo": True}},
                {"portal_auto_apply": {"naukri": "yes"}}):
        assert owner_client.post("/api/profiles", json={**VALID, **bad}).status_code == 422, bad


def test_lists_are_normalised(owner_client):
    r = owner_client.post("/api/profiles", json={**VALID, "keywords": [" Python ", "python", "", "SQL"],
                                                 "work_modes": ["remote", "remote"]})
    assert r.json()["keywords"] == ["Python", "SQL"] and r.json()["work_modes"] == ["remote"]


def test_get_put_and_missing(owner_client):
    pid = owner_client.post("/api/profiles", json=VALID).json()["id"]
    assert owner_client.get(f"/api/profiles/{pid}").json()["name"] == VALID["name"]
    r = owner_client.put(f"/api/profiles/{pid}", json={**VALID, "name": "New", "auto_apply": True})
    assert r.status_code == 200 and r.json()["name"] == "New" and r.json()["auto_apply"] is True
    assert owner_client.get("/api/profiles/999").status_code == 404
    assert owner_client.put("/api/profiles/999", json=VALID).status_code == 404
    assert owner_client.delete("/api/profiles/999").status_code == 404


def test_delete_archives_and_keeps_applications(owner_client, session, make_job):
    from jobapp.models import Application, Profile
    pid = owner_client.post("/api/profiles", json=VALID).json()["id"]
    job = make_job()
    session.add(Application(job_id=job.id, profile_id=pid, score=80, matched_keywords=[])); session.commit()
    assert owner_client.delete(f"/api/profiles/{pid}").status_code == 204
    assert owner_client.get("/api/profiles").json() == []
    assert owner_client.get(f"/api/profiles/{pid}").status_code == 404
    session.expire_all()
    assert session.get(Profile, pid).archived is True
    assert session.query(Application).count() == 1


def test_requires_owner(client):
    assert client.get("/api/profiles").status_code == 401


def test_min_ctc_round_trip_and_rejects_negative(owner_client):
    r = owner_client.post("/api/profiles", json={**VALID, "min_ctc_lpa": 20})
    assert r.status_code == 201 and r.json()["min_ctc_lpa"] == 20
    pid = r.json()["id"]
    assert owner_client.get(f"/api/profiles/{pid}").json()["min_ctc_lpa"] == 20
    assert owner_client.post("/api/profiles", json={**VALID, "min_ctc_lpa": -1}).status_code == 422


def test_switching_auto_apply_on_queues_the_sites_waiting_review_jobs(owner_client, make_application, session):
    from datetime import timedelta
    from jobapp.models import Application, Profile
    from jobapp.timeutil import now_utc

    pid = owner_client.post("/api/profiles", json={**VALID, "min_score": 60}).json()["id"]
    profile = session.get(Profile, pid)
    ready = make_application(status="matched", score=80, profile=profile)
    low = make_application(status="matched", score=40, profile=profile)
    old = make_application(status="matched", score=90, profile=profile)
    old.created_at = now_utc() - timedelta(days=10)
    other = make_application(status="matched", score=90)  # no profile: not this profile's job
    session.commit()

    r = owner_client.put(f"/api/profiles/{pid}", json={**VALID, "min_score": 60, "auto_apply": True})
    assert r.status_code == 200 and r.json()["queued_from_review"] == 1
    session.expire_all()
    status = lambda a: session.get(Application, a.id).status
    assert status(ready) == "queued"
    assert [status(a) for a in (low, old, other)] == ["matched", "matched", "matched"]

    # Saving again with auto-apply already on queues nothing more: only switching it on catches up.
    later = make_application(status="matched", score=80, profile=session.get(Profile, pid))
    r = owner_client.put(f"/api/profiles/{pid}", json={**VALID, "min_score": 60, "auto_apply": True})
    assert r.json()["queued_from_review"] == 0 and status(later) == "matched"

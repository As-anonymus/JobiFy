JOB = {"title": "Engineer", "company": "Acme", "location": "", "start": "2021-07", "end": "", "current": True, "description": "Built it"}
SCHOOL = {"school": "Example Institute", "degree": "B.Tech", "field": "Computer Science", "start": "2014", "end": "2018", "grade": ""}


def test_history_is_saved_and_read_back(owner_client):
    assert owner_client.get("/api/history").json() == {"work": [], "education": []}
    body = {"work": [JOB], "education": [SCHOOL]}
    assert owner_client.put("/api/history", json=body).json() == body
    assert owner_client.get("/api/history").json() == body


def test_bad_entries_are_refused_and_nothing_changes(owner_client):
    owner_client.put("/api/history", json={"work": [JOB], "education": []})
    for bad in ({**JOB, "title": " "}, {**JOB, "start": "July 2021"}, {**JOB, "start": "2021-13"},
                {**JOB, "current": False, "end": "2020-01"}):
        assert owner_client.put("/api/history", json={"work": [bad], "education": []}).status_code == 422
    assert owner_client.put("/api/history", json={"work": [], "education": [{**SCHOOL, "school": ""}]}).status_code == 422
    assert owner_client.get("/api/history").json()["work"] == [JOB]


def test_a_current_job_has_no_end(owner_client):
    got = owner_client.put("/api/history", json={"work": [{**JOB, "end": "2022-01"}], "education": []}).json()
    assert got["work"][0]["end"] == ""


def test_suggestions_are_offered_but_not_saved(owner_client, monkeypatch, tmp_path):
    from jobapp.api import history as api
    pdf = tmp_path / "r.pdf"
    pdf.write_bytes(b"x")
    monkeypatch.setattr(api, "resume_for", lambda session, job, settings: pdf)
    monkeypatch.setattr(api, "extract_text", lambda p: "Experience\nEngineer, Acme Jul 2021 - Present\n")
    assert owner_client.get("/api/history/suggestions").json()["work"][0]["company"] == "Acme"
    assert owner_client.get("/api/history").json() == {"work": [], "education": []}
    monkeypatch.setattr(api, "extract_text", lambda p: (_ for _ in ()).throw(ValueError("bad pdf")))
    assert owner_client.get("/api/history/suggestions").json() == {"work": [], "education": []}


def test_only_the_owner_reads_it(client):
    assert client.get("/api/history").status_code in (401, 403)

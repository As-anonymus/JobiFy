from jobapp import topics

AUTH = "Are you legally authorized to work in the country where this job is located?"
YN = ["Yes", "No"]


def _said(client):
    return {t["topic"]: t["answer"] for t in client.get("/api/answers/topics").json()}


def test_topics_are_listed_confirmed_and_forgotten(owner_client):
    assert set(_said(owner_client)) == set(topics.TOPICS) and set(_said(owner_client).values()) == {""}
    owner_client.put("/api/answers/topics", json={"topic": "adult", "answer": "Yes"})
    assert _said(owner_client)["adult"] == "Yes"
    owner_client.put("/api/answers/topics", json={"topic": "adult", "answer": ""})
    assert _said(owner_client)["adult"] == ""
    assert owner_client.put("/api/answers/topics", json={"topic": "adult", "answer": "maybe"}).status_code == 422


def test_the_topic_is_offered_until_confirmed(owner_client):
    ask = lambda: owner_client.post("/api/answers/suggest", json={"text": AUTH, "kind": "choice", "options": YN}).json()
    assert ask()["topic"] == {"key": "right_to_work", "label": topics.TOPICS["right_to_work"]}
    owner_client.put("/api/answers/topics", json={"topic": "right_to_work", "answer": "Yes"})
    assert "topic" not in ask()


def test_answering_with_always_confirms_the_topic(owner_client, session, make_application):
    def answer(**extra):
        app = make_application(status="needs_answer")
        app.pending_questions = [{"text": AUTH, "kind": "choice", "options": YN}]
        session.merge(app)
        session.commit()
        r = owner_client.post(f"/api/applications/{app.id}/answers", json={"answers": [{"question": AUTH, "answer": "Yes", **extra}]})
        assert r.status_code == 200
    answer()
    assert _said(owner_client)["right_to_work"] == ""
    answer(always=True)
    assert _said(owner_client)["right_to_work"] == "Yes"


def test_only_the_owner_sees_them(client):
    assert client.get("/api/answers/topics").status_code in (401, 403)

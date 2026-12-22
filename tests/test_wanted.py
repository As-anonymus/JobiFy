from sqlalchemy import select

from jobapp import wanted
from jobapp.answers import Question
from jobapp.models import AnswerEntry, WantedAnswer
from jobapp.timeutil import now_utc


def _labels(session):
    return [i["label"] for i in wanted.missing(session, now_utc())]


def test_questions_that_stopped_applications_come_first(session, make_application):
    a = make_application(status="skipped")
    a.last_error = "Fractal Analytics needs: What is your location preference?, Pending Duration of Notice Period"
    b = make_application(status="skipped")
    b.last_error = "Greenhouse refused the form: School: School is required.; Degree: Degree is required.; Discipline: Dis\u2026"
    c = make_application(status="needs_answer")
    c.pending_questions = [{"text": "Which shift suits you?", "kind": "choice", "options": ["Day", "Night"]}]
    session.commit()
    items = {i["label"]: i for i in wanted.missing(session, now_utc())}
    assert {"What is your location preference?", "Pending Duration of Notice Period", "School", "Degree"} <= set(items)
    assert items["Which shift suits you?"]["options"] == ["Day", "Night"]
    assert items["School"]["companies"] and not items["Graduation year"]["companies"]
    assert not any("Dis" in k and "\u2026" in k for k in items)


def test_an_answer_saves_it_for_good_and_a_dismissed_one_stays_away(session):
    assert "Graduation year" in _labels(session)
    wanted.save(session, Question("Graduation year", "number"), "2021")
    assert "Graduation year" not in _labels(session)
    wanted.dismiss(session, "Preferred first name", now_utc())
    assert "Preferred first name" not in _labels(session)


def test_a_form_question_is_kept_once_with_its_companies(session):
    for company in ("Acme", "Beta", "Acme"):
        wanted.note(session, Question("Years with Kubernetes?"), company, now_utc())
    wanted.note(session, Question("Create a password"), "Acme", now_utc())
    wanted.note(session, Question("I agree to the privacy policy"), "Acme", now_utc())
    session.commit()
    row = session.scalars(select(WantedAnswer)).one()
    assert row.companies == ["Acme", "Beta"]
    wanted.save(session, Question("Years with Kubernetes?"), "2")
    assert session.scalars(select(WantedAnswer)).all() == []


def test_api(owner_client, session):
    items = owner_client.get("/api/answers/missing").json()
    assert any(i["label"] == "Graduation year" for i in items)
    body = {"label": "Graduation year", "kind": "number", "options": []}
    assert owner_client.post("/api/answers/missing", json={**body, "answer": "soon"}).status_code == 422
    assert owner_client.post("/api/answers/missing", json={**body, "answer": " "}).status_code == 422
    left = owner_client.post("/api/answers/missing", json={**body, "answer": "2021"}).json()
    assert not any(i["label"] == "Graduation year" for i in left)
    assert session.scalar(select(AnswerEntry).where(AnswerEntry.label == "Graduation year")).answer == "2021"
    left = owner_client.post("/api/answers/missing/dismiss", json={"label": "Current company"}).json()
    assert not any(i["label"] == "Current company" for i in left)

import json
import logging

import httpx
import pytest

from jobapp.help import guide
from jobapp.models import ApplicationEvent

KEY = "sk-test-key-123"


@pytest.fixture
def ask(owner_client, fake_keyring):
    """An owner client with a fake AI; `ask.seen` records each prompt, `ask.reply` is the model's text."""
    state = {"reply": "Review is where new matches wait.\nSections: review", "status": 200}
    seen = []

    def handler(req):
        body = json.loads(req.content)
        seen.append(body)
        if state["status"] != 200:
            return httpx.Response(state["status"], json={"error": "x"})
        return httpx.Response(200, json={"choices": [{"message": {"content": state["reply"]}}]})

    owner_client.app.state.ai_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    owner_client.put("/api/connections/ai", json={"provider": "openai", "key": KEY, "model": "m1"})
    owner_client.seen, owner_client.state = seen, state
    return owner_client


def test_sections_parse_and_cover_core_topics():
    sections = guide.load_sections()
    assert len(sections) >= 30
    assert all(s.body.strip() and s.title.strip() and s.id for s in sections)
    assert len({s.id for s in sections}) == len(sections)
    titles = " | ".join(s.title for s in sections)
    for topic in ("Review", "Tracker", "Take over", "Recruiter emails", "Answer bank", "Pacing"):
        assert topic in titles
    assert guide.load_sections() is guide.load_sections()  # cached


def test_guide_leaks_no_owner_details():
    text = " ".join(s.title + " " + s.body for s in guide.load_sections())
    for bad in ("adi" + "betu", "84050" + "04518", "Adi" + "tya", "Sin" + "gh", ".py", "keyring", "Keychain", "apify_token"):
        assert bad not in text


def test_get_help_lists_sections(owner_client):
    r = owner_client.get("/api/help")
    assert r.status_code == 200
    first = r.json()["sections"][0]
    assert set(first) == {"id", "title", "body"}


def test_help_requires_owner(client):
    assert client.get("/api/help").status_code in (401, 403)
    assert client.post("/api/help/ask", json={"question": "hi"}).status_code in (401, 403)


def test_ask_returns_answer_and_sources(ask):
    r = ask.post("/api/help/ask", json={"question": "What is Review?"})
    assert r.status_code == 200, r.text
    assert r.json() == {"answer": "Review is where new matches wait.", "sources": ["review"]}
    prompt = json.dumps(ask.seen[0])
    assert "What is Review?" in prompt and "Sections:" in prompt and KEY not in r.text


def test_answer_without_sections_line(ask):
    ask.state["reply"] = "Just an answer, no list."
    r = ask.post("/api/help/ask", json={"question": "hello"})
    assert r.status_code == 200 and r.json() == {"answer": "Just an answer, no list.", "sources": []}


def test_unknown_source_ids_dropped(ask):
    ask.state["reply"] = "Yes.\nSections: review, nonsense, tracker"
    assert ask.post("/api/help/ask", json={"question": "q"}).json()["sources"] == ["review", "tracker"]


def test_ask_without_ai_is_409(owner_client, fake_keyring):
    r = owner_client.post("/api/help/ask", json={"question": "hello"})
    assert r.status_code == 409 and r.json()["detail"] == "Connect an AI provider in Profile › Connections"


def test_ask_rate_limited_429(ask):
    for _ in range(30):
        assert ask.post("/api/help/ask", json={"question": "q"}).status_code == 200
    r = ask.post("/api/help/ask", json={"question": "q"})
    assert r.status_code == 429 and r.json()["detail"] == "Too many questions — try again in a bit"


def test_rate_limit_window_rolls(ask, monkeypatch):
    from jobapp.api import help as api

    t = [1000.0]
    monkeypatch.setattr(api, "_now", lambda: t[0])
    for _ in range(30):
        ask.post("/api/help/ask", json={"question": "q"})
    assert ask.post("/api/help/ask", json={"question": "q"}).status_code == 429
    t[0] += 3601
    assert ask.post("/api/help/ask", json={"question": "q"}).status_code == 200


def test_ask_unknown_app_404(ask):
    r = ask.post("/api/help/ask", json={"question": "q", "app_id": 9999})
    assert r.status_code == 404 and not ask.seen


@pytest.mark.parametrize("q", ["", "   ", "x" * 501])
def test_question_length_422(ask, q):
    assert ask.post("/api/help/ask", json={"question": q}).status_code == 422
    assert not ask.seen
    assert ask.post("/api/help/ask", json={"question": "x" * 500}).status_code == 200


def test_ai_auth_error_502(ask):
    ask.state["status"] = 401
    r = ask.post("/api/help/ask", json={"question": "q"})
    assert r.status_code == 502 and r.json()["detail"] == "AI key rejected — check Profile → Connections"


def test_ai_other_error_502(ask):
    ask.state["status"] = 500
    r = ask.post("/api/help/ask", json={"question": "q"})
    assert r.status_code == 502 and "AI provider error" in r.json()["detail"]


def test_job_context_excludes_sensitive(ask, session, make_application):
    app = make_application(status="failed", title="Data Scientist", company="Acme Health")
    app.last_error = "Write to recruiter@secret-corp.com failed"
    app.job.description = "DESCRIPTION-SECRET " * 100
    app.job.salary_text = "SALARY-SECRET"
    app.job.emails = ["recruiter@secret-corp.com"]
    app.pending_questions = [{"label": "PENDING-Q-SECRET"}]
    session.add_all([
        ApplicationEvent(application_id=app.id, kind="answered", source="owner", detail="ANSWER-SECRET 18 LPA"),
        ApplicationEvent(application_id=app.id, kind="mail_sent", source="gmail", detail="to boss@secret-corp.com"),
        ApplicationEvent(application_id=app.id, kind="failed", source="naukri", detail="Form changed"),
    ])
    session.commit()
    r = ask.post("/api/help/ask", json={"question": "why?", "app_id": app.id})
    assert r.status_code == 200, r.text
    prompt = json.dumps(ask.seen[0])
    for secret in ("ANSWER-SECRET", "secret-corp.com", "DESCRIPTION-SECRET", "SALARY-SECRET", "PENDING-Q-SECRET"):
        assert secret not in prompt
    assert "Acme Health" in prompt and "Form changed" in prompt and "failed" in prompt


def test_job_context_shape(session, make_application):
    app = make_application(status="matched")
    ctx = guide.job_context(app)
    assert set(ctx) == {"title", "company", "portal", "found_via", "status", "last_error", "link_checked",
                        "external_kind", "events"}
    assert ctx["portal"] == "Naukri" and ctx["link_checked"] is False


def test_job_context_keeps_only_20_recent_events(session, make_application):
    app = make_application()
    for i in range(25):
        session.add(ApplicationEvent(application_id=app.id, kind="queued", source="s", detail=f"d{i}"))
    session.commit()
    session.refresh(app)
    events = guide.job_context(app)["events"]
    assert len(events) == 20 and events[0]["detail"] == "d24"


def test_nothing_sensitive_is_logged(ask, caplog):
    caplog.set_level(logging.DEBUG)
    ask.state["reply"] = "ANSWER-TEXT-XYZ\nSections: review"
    ask.post("/api/help/ask", json={"question": "QUESTION-TEXT-XYZ"})
    assert "QUESTION-TEXT-XYZ" not in caplog.text and "ANSWER-TEXT-XYZ" not in caplog.text

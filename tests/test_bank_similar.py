"""Same question, different words: merge suggestions in the bank and "Same as" for new questions.
Meaning (the local embedding model) only suggests; the owner confirms. Ollama is faked here."""
import httpx
import pytest

from jobapp import bank_similar
from jobapp.models import AnswerEntry, AnswerPairDismissal, Application

VECTORS = {  # tiny fake embeddings: same direction = same meaning; every other text points its own way
    "How many years of experience do you have in Python?": [1, 0, 0],
    "Python experience (years)": [0.97, 0.2, 0],
    "Total years of Python work": [0.96, 0.25, 0],
}


def _vector(text):
    import hashlib
    if text in VECTORS:
        return VECTORS[text] + [0] * 61
    v = [0] * 64
    v[3 + int(hashlib.md5(text.encode()).hexdigest(), 16) % 61] = 1
    return v


@pytest.fixture(autouse=True)
def fake_ollama(owner_client):
    bank_similar._cache.clear()

    def handler(request: httpx.Request) -> httpx.Response:
        import json
        texts = json.loads(request.content)["input"]
        return httpx.Response(200, json={"embeddings": [_vector(t) for t in texts]})
    owner_client.app.state.ai_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    yield
    bank_similar._cache.clear()


def _add(session, label, answer="3", kind="text", aliases=None, **kw):
    e = AnswerEntry(label=label, answer=answer, kind=kind, aliases=aliases if aliases is not None else [label.lower()], **kw)
    session.add(e)
    session.commit()
    return e


def test_similar_lists_wording_variants_first_then_meaning(owner_client, session):
    genai = _add(session, "How many years of experience do you have in GEN AI?")
    gen2 = _add(session, "How many years of experience do you have in Generative Ai?")
    py = _add(session, "How many years of experience do you have in Python?")
    py2 = _add(session, "Python experience (years)")
    _add(session, "HP — Application Questions — Python experience (years)")  # company-specific: never offered
    pairs = owner_client.get("/api/answers/similar").json()
    got = [({p["a"]["id"], p["b"]["id"]}, p["how"]) for p in pairs]
    assert got[0] == ({genai.id, gen2.id}, "wording")
    assert ({py.id, py2.id}, "meaning") in got
    assert all("HP —" not in p["a"]["label"] + p["b"]["label"] for p in pairs)


def test_merge_keeps_one_answer_and_the_other_wording_as_an_alias(owner_client, session):
    keep = _add(session, "Current CTC", "23", aliases=["current ctc"], usage_count=3)
    drop_id = _add(session, "CCTC", "23", usage_count=1).id
    r = owner_client.post("/api/answers/merge", json={"keep_id": keep.id, "drop_id": drop_id})
    assert r.status_code == 200 and r.json()["usage_count"] == 4 and r.json()["aliases"] == ["current ctc"]  # CCTC already reads as it
    session.expire_all()
    assert session.get(AnswerEntry, drop_id) is None


def test_not_the_same_is_never_suggested_again(owner_client, session):
    py = _add(session, "How many years of experience do you have in Python?")
    py2 = _add(session, "Python experience (years)")
    assert owner_client.post("/api/answers/not-same", json={"keep_id": py2.id, "drop_id": py.id}).status_code == 204
    assert session.query(AnswerPairDismissal).count() == 1
    pairs = owner_client.get("/api/answers/similar").json()
    assert not any({p["a"]["id"], p["b"]["id"]} == {py.id, py2.id} for p in pairs)


def test_suggest_offers_the_answer_in_the_question_shape_but_never_a_hidden_one(owner_client, session):
    _add(session, "How many years of experience do you have in Python?", "3")
    _add(session, "Current CTC", "23", aliases=["current ctc"], sensitive=True)
    r = owner_client.post("/api/answers/suggest", json={"text": "Total years of Python work", "kind": "choice",
                                                         "options": ["0-2", "2.5-4", "5+"]}).json()
    assert r["value"] == "2.5-4" and r["how"] == "meaning"
    assert owner_client.post("/api/answers/suggest", json={"text": "Current CTC (fixed)"}).json() == {}


def test_suggest_without_ollama_still_offers_wording_near_misses(owner_client, session):
    def down(request):
        raise httpx.ConnectError("refused")
    owner_client.app.state.ai_http = httpx.AsyncClient(transport=httpx.MockTransport(down))
    _add(session, "What is your notice period?", "30", "number")
    r = owner_client.post("/api/answers/suggest", json={"text": "What is your notice period in days?", "kind": "number"}).json()
    assert r["value"] == "30" and r["how"] == "wording"
    assert owner_client.get("/api/answers/similar").status_code == 200  # wording only, no error


def test_same_as_kept_as_offered_joins_the_entry_instead_of_a_new_one(owner_client, session, make_application):
    py = _add(session, "How many years of experience do you have in Python?", "3")
    app = make_application(status="needs_answer")
    app.pending_questions = [{"text": "Total years of Python work", "kind": "text", "options": []}]
    session.merge(app)
    session.commit()
    before = session.query(AnswerEntry).count()
    r = owner_client.post(f"/api/applications/{app.id}/answers",
                          json={"answers": [{"question": "Total years of Python work", "answer": "3", "same_as": py.id}]})
    assert r.status_code == 200
    session.expire_all()
    assert session.query(AnswerEntry).count() == before
    assert "total years of python work" in session.get(AnswerEntry, py.id).aliases


def test_meaning_never_pairs_a_swapped_subject_or_yes_no_with_a_number():
    from jobapp.bank_similar import meaning_pairable
    E = lambda label, answer: AnswerEntry(label=label, answer=answer, aliases=[])
    assert not meaning_pairable(E("Please enter your Annual Current CTC in INR:", "23"),
                                E("Please enter your Annual Expected CTC in INR:", "28"))
    assert not meaning_pairable(E("How many years of experience do you have in Sales Cloud?", "0-2"),
                                E("How many years of experience do you have in Service Cloud?", "0-2"))
    assert not meaning_pairable(E("What is your notice period ?", "30"), E("Are you serving notice period?", "Yes"))
    assert meaning_pairable(E("Are you currently residing in Bengaluru or willing to relocate to Bengaluru?", "Yes"),
                            E("Are you currently residing in Bengaluru, Karnataka or willing to relocate to Bengaluru?", "Yes"))

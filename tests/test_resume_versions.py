from datetime import datetime, timezone

import httpx
import pytest

from jobapp.ai import AIClient, AIError
from jobapp.models import ResumeVersion
from jobapp.resume_versions import VersionError, delete_version, resume_for, seed_v1, set_default


@pytest.fixture
def original(settings):
    settings.resume_path.parent.mkdir(parents=True, exist_ok=True)
    settings.resume_path.write_bytes(b"%PDF original")
    return settings.resume_path


def add_version(session, settings, number, job_id=None, default=False):
    d = settings.data_dir / "resume" / "versions"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"v{number}.pdf"
    p.write_bytes(f"%PDF v{number}".encode())
    session.add(ResumeVersion(number=number, job_id=job_id, pdf_path=str(p), is_default=default,
                              created_at=datetime.now(timezone.utc)))
    session.commit()
    return p


def test_seed_v1_idempotent(session, settings, original):
    seed_v1(session, settings)
    seed_v1(session, settings)
    rows = session.query(ResumeVersion).all()
    assert len(rows) == 1 and rows[0].number == 1 and rows[0].is_default
    assert rows[0].pdf_path == str(original) and rows[0].content_json is None


def test_resume_for_prefers_job_version_then_default(session, settings, original, make_job):
    seed_v1(session, settings)
    job = make_job()
    assert resume_for(session, job.id, settings) == original
    v2 = add_version(session, settings, 2)
    set_default(session, 2)
    assert resume_for(session, job.id, settings) == v2
    v3 = add_version(session, settings, 3, job_id=job.id)
    assert resume_for(session, job.id, settings) == v3
    assert resume_for(session, None, settings) == v2


def test_job_version_not_used_for_other_job(session, settings, original, make_job):
    seed_v1(session, settings)
    a, b = make_job(), make_job()
    add_version(session, settings, 2, job_id=a.id)
    assert resume_for(session, b.id, settings) == original


def test_delete_default_falls_back_to_v1(session, settings, original, make_job):
    seed_v1(session, settings)
    job = make_job()
    p = add_version(session, settings, 2, job_id=job.id)
    set_default(session, 2)
    delete_version(session, 2, settings)
    assert not p.exists()
    assert session.query(ResumeVersion).filter_by(is_default=True).one().number == 1
    assert resume_for(session, job.id, settings) == original


def test_v1_undeletable(session, settings, original):
    seed_v1(session, settings)
    with pytest.raises(VersionError):
        delete_version(session, 1, settings)
    assert original.read_bytes() == b"%PDF original"


def test_versions_api(owner_client, session, settings, original, make_job):
    job = make_job(title="DS", company="Acme")
    add_version(session, settings, 2, job_id=job.id)
    rows = owner_client.get("/api/resume/versions").json()
    assert [r["number"] for r in rows] == [1, 2]
    assert rows[0]["is_default"] and rows[1]["job_title"] == "DS" and rows[1]["company"] == "Acme"
    assert owner_client.get("/api/resume/versions/2/pdf").content == b"%PDF v2"
    assert owner_client.post("/api/resume/versions/2/default").status_code == 204
    assert owner_client.delete("/api/resume/versions/1").status_code == 409
    assert owner_client.delete("/api/resume/versions/2").status_code == 204
    assert owner_client.delete("/api/resume/versions/9").status_code == 404


# --- AI client and connection ---

KEY = "sk-SECRET-KEY-123"


def mock_client(handler, provider="openai", model="m1"):
    return AIClient(provider, KEY, model, httpx.AsyncClient(transport=httpx.MockTransport(handler)))


async def test_list_models_per_provider():
    seen = []

    def handler(req):
        seen.append(str(req.url))
        if "generativelanguage" in req.url.host:
            return httpx.Response(200, json={"models": [{"name": "models/gem-b", "supportedGenerationMethods": ["generateContent"]},
                                                        {"name": "models/emb", "supportedGenerationMethods": ["embedContent"]},
                                                        {"name": "models/gem-a"}]})
        return httpx.Response(200, json={"data": [{"id": "z"}, {"id": "a"}]})

    assert await mock_client(handler, "openai").list_models() == ["a", "z"]
    assert await mock_client(handler, "xai").list_models() == ["a", "z"]
    assert await mock_client(handler, "gemini").list_models() == ["gem-a", "gem-b"]
    assert seen == ["https://api.openai.com/v1/models", "https://api.x.ai/v1/models",
                    "https://generativelanguage.googleapis.com/v1beta/models"]


async def test_gemini_key_in_header_not_url():
    reqs = []

    def handler(req):
        reqs.append(req)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "hi"}]}}]})

    assert await mock_client(handler, "gemini", "gem-1").complete("sys", "usr") == "hi"
    r = reqs[0]
    assert r.headers["x-goog-api-key"] == KEY and KEY not in str(r.url) and "key=" not in str(r.url)
    assert r.url.path.endswith("/models/gem-1:generateContent")


async def test_openai_complete_uses_bearer():
    def handler(req):
        assert req.headers["authorization"] == f"Bearer {KEY}"
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    assert await mock_client(handler).complete("s", "u") == "ok"


async def test_ai_key_never_in_responses_or_errors():
    def echo(req):
        return httpx.Response(500, text=f"bad request with key {KEY}")

    with pytest.raises(AIError) as ei:
        await mock_client(echo).complete("s", "u")
    assert KEY not in str(ei.value) and KEY not in repr(mock_client(echo)) and "500" in str(ei.value)

    def rejected(req):
        return httpx.Response(401, text=KEY)

    with pytest.raises(AIError, match="AI key rejected") as ei:
        await mock_client(rejected).list_models()
    assert KEY not in str(ei.value)

    def slow(req):
        raise httpx.ReadTimeout(f"timeout {KEY}")

    with pytest.raises(AIError, match="AI took too long") as ei:
        await mock_client(slow).complete("s", "u")
    assert KEY not in str(ei.value)


def test_ai_connection_api_never_returns_key(owner_client, fake_keyring):
    assert owner_client.get("/api/connections").json()["ai"] == {"provider": None, "model": None, "connected": False, "local": {"use": False, "model": None}}
    r = owner_client.put("/api/connections/ai", json={"provider": "gemini", "key": KEY})
    assert r.status_code == 204 and fake_keyring[("jobapp", "ai_key")] == KEY
    assert owner_client.put("/api/connections/ai", json={"provider": "gemini", "model": "g1"}).status_code == 204
    r = owner_client.get("/api/connections")
    assert r.json()["ai"] == {"provider": "gemini", "model": "g1", "connected": True, "local": {"use": False, "model": None}} and KEY not in r.text
    assert owner_client.put("/api/connections/ai", json={"provider": "nope"}).status_code == 422
    r = owner_client.put("/api/connections/ai", json={"provider": "xai", "key": "k" * 500})
    assert r.status_code == 422 and "kkkk" not in r.text
    assert owner_client.delete("/api/connections/ai").status_code == 204
    assert owner_client.get("/api/connections").json()["ai"]["connected"] is False
    assert ("jobapp", "ai_key") not in fake_keyring


def test_ai_models_and_test_endpoints_hide_key(owner_client, fake_keyring):
    def handler(req):
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "m-1"}]})
        return httpx.Response(401, text=f"invalid key {KEY}")

    owner_client.app.state.ai_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    assert owner_client.get("/api/connections/ai/models").status_code == 409
    owner_client.put("/api/connections/ai", json={"provider": "openai", "key": KEY, "model": "m-1"})
    assert owner_client.get("/api/connections/ai/models?provider=openai").json() == {"models": ["m-1"]}
    r = owner_client.post("/api/connections/ai/test")
    assert r.json() == {"ok": False, "message": "AI key rejected"} and KEY not in r.text


def test_resume_for_skips_missing_version_file_and_handles_missing_original(session, settings, make_job):
    seed_v1(session, settings)  # original file does not exist
    job = make_job()
    p2 = add_version(session, settings, 2, job_id=job.id)
    p3 = add_version(session, settings, 3, job_id=job.id)
    p3.unlink()
    assert resume_for(session, job.id, settings) == p2
    p2.unlink()
    assert resume_for(session, job.id, settings) == settings.resume_path  # caller reports "not found"
    settings.resume_path = None
    assert not resume_for(session, job.id, settings).is_file()


def test_switching_provider_drops_the_old_key(owner_client, fake_keyring):
    owner_client.put("/api/connections/ai", json={"provider": "openai", "key": KEY, "model": "m"})
    assert owner_client.put("/api/connections/ai", json={"provider": "gemini"}).status_code == 204
    assert ("jobapp", "ai_key") not in fake_keyring
    ai = owner_client.get("/api/connections").json()["ai"]
    assert ai == {"provider": "gemini", "model": None, "connected": False, "local": {"use": False, "model": None}}
    assert owner_client.get("/api/connections/ai/models").status_code == 409


def test_non_ascii_key_is_a_clean_400(owner_client, fake_keyring):
    r = owner_client.put("/api/connections/ai", json={"provider": "openai", "key": "sk-\u201cquote"})
    assert r.status_code == 400 and "quote" not in r.text and ("jobapp", "ai_key") not in fake_keyring


async def test_non_ascii_key_in_client_maps_to_key_rejected():
    c = AIClient("openai", "sk-\u201cx", "m", httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200))))
    with pytest.raises(AIError, match="AI key rejected"):
        await c.list_models()

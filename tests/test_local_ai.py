"""Local AI: Ollama on this Mac (127.0.0.1), no key, switched on beside the online provider, whose key
and model stay saved, so switching back is one tap."""
import asyncio
import json

import httpx

from jobapp.ai import AIClient, configured_client
from jobapp.models import AppSettings

KEY = "sk-test-123"


def _transport(seen):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/v1/models":
            if request.url.host == "127.0.0.1":
                return httpx.Response(200, json={"data": [{"id": "gemma-small"}, {"id": "embeddinggemma-300M"}]})
            return httpx.Response(200, json={"data": [{"id": "gpt-x"}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": "Dear recruiter"}}]})
    return httpx.MockTransport(handler)


def test_local_talks_to_this_mac_only_and_sends_no_key():
    seen = []
    client = AIClient("local", "", "gemma-small", httpx.AsyncClient(transport=_transport(seen)))
    assert asyncio.run(client.complete("sys", "user")) == "Dear recruiter"
    assert seen[0].url.host == "127.0.0.1" and seen[0].url.port == 11434
    assert "authorization" not in seen[0].headers
    assert json.loads(seen[0].content)["model"] == "gemma-small"


def test_local_switch_wins_and_the_online_one_stays_saved(session, fake_keyring):
    settings = session.get(AppSettings, 1) or AppSettings(id=1)
    settings.ai_provider, settings.ai_model = "openai", "gpt-x"
    settings.ai_use_local, settings.ai_local_model = True, "gemma-small"
    session.add(settings)
    session.commit()
    from jobapp.config import set_secret
    set_secret("ai_key", KEY)
    assert configured_client(session).provider == "local"
    assert configured_client(session, online=True).provider == "openai"


def test_switching_to_local_and_back_keeps_the_online_key(owner_client, fake_keyring):
    seen = []
    owner_client.app.state.ai_http = httpx.AsyncClient(transport=_transport(seen))
    owner_client.put("/api/connections/ai", json={"provider": "openai", "key": KEY, "model": "gpt-x"})
    assert owner_client.get("/api/connections/ai/local/models").json() == {"models": ["gemma-small"]}
    assert owner_client.put("/api/connections/ai/local", json={"use": True, "model": "gemma-small"}).status_code == 204
    ai = owner_client.get("/api/connections").json()["ai"]
    assert ai["local"] == {"use": True, "model": "gemma-small"} and ai["connected"] and ai["provider"] == "openai"
    assert owner_client.get("/api/connections/ai/models?provider=openai").json() == {"models": ["gpt-x"]}
    owner_client.put("/api/connections/ai/local", json={"use": False})
    ai = owner_client.get("/api/connections").json()["ai"]
    assert ai["local"]["use"] is False and ai["local"]["model"] == "gemma-small" and ai["connected"]


def test_local_models_says_plainly_when_ollama_is_not_running(owner_client):
    def down(request):
        raise httpx.ConnectError("refused")
    owner_client.app.state.ai_http = httpx.AsyncClient(transport=httpx.MockTransport(down))
    r = owner_client.get("/api/connections/ai/local/models")
    assert r.status_code == 503 and "isn't running" in r.json()["detail"]

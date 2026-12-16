"""The "local" AI provider: Ollama on this Mac (127.0.0.1), no key, the OpenAI-compatible endpoints."""
import asyncio
import json

import httpx

from jobapp.ai import AIClient, configured_client
from jobapp.models import AppSettings


def _transport(seen):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "gemma-small"}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": "Dear recruiter"}}]})
    return httpx.MockTransport(handler)


def test_local_talks_to_this_mac_only_and_sends_no_key():
    seen = []
    client = AIClient("local", "", "gemma-small", httpx.AsyncClient(transport=_transport(seen)))
    assert asyncio.run(client.list_models()) == ["gemma-small"]
    assert asyncio.run(client.complete("sys", "user")) == "Dear recruiter"
    assert all(r.url.host == "127.0.0.1" and r.url.port == 11434 for r in seen)
    assert all("authorization" not in r.headers for r in seen)
    assert json.loads(seen[1].content)["model"] == "gemma-small"


def test_local_is_configured_without_a_key(session, fake_keyring):
    settings = session.get(AppSettings, 1) or AppSettings(id=1)
    settings.ai_provider, settings.ai_model = "local", "gemma-small"
    session.add(settings)
    session.commit()
    client = configured_client(session)
    assert client is not None and client.provider == "local"


def test_connect_local_needs_no_key(owner_client, fake_keyring):
    seen = []
    owner_client.app.state.ai_http = httpx.AsyncClient(transport=_transport(seen))
    assert owner_client.put("/api/connections/ai", json={"provider": "local"}).status_code == 204
    assert owner_client.get("/api/connections/ai/models?provider=local").json() == {"models": ["gemma-small"]}
    ai = owner_client.get("/api/connections").json()["ai"]
    assert ai == {"provider": "local", "model": None, "connected": True}

"""Local AI setup from the app: Ollama's model list and its /api/pull stream, faked with a mock transport."""
import asyncio
import json

import httpx
from sqlalchemy.orm import Session

from jobapp.bank_similar import EMBED_MODEL
from jobapp.local_llm import DEFAULT_MODEL
from jobapp.local_models import ModelPuller, install_hint
from jobapp.models import AppSettings


def ollama(tags=(), pull_lines=None, running=True):
    pulled = []

    def handler(req: httpx.Request) -> httpx.Response:
        if not running:
            raise httpx.ConnectError("refused")
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": t} for t in tags]})
        if req.url.path == "/api/pull":
            name = json.loads(req.content)["model"]
            pulled.append(name)
            lines = pull_lines(name) if pull_lines else [{"status": "pulling manifest"},
                                                          {"status": "downloading", "total": 100, "completed": 40},
                                                          {"status": "success"}]
            return httpx.Response(200, content="\n".join(json.dumps(l) for l in lines).encode())
        return httpx.Response(404)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), pulled


def run(coro):
    return asyncio.run(coro)


async def _finish(p: ModelPuller):
    while p.state["running"]:
        await asyncio.sleep(0)


def test_setup_lists_the_missing_models(engine):
    http, _ = ollama(tags=[EMBED_MODEL])
    s = run(ModelPuller(lambda: Session(engine), http).setup())
    assert s["ollama"] and s["missing"] == [DEFAULT_MODEL] and s["size"]
    http, _ = ollama(running=False)
    assert run(ModelPuller(lambda: Session(engine), http).setup())["ollama"] is False


def test_an_untagged_name_counts_as_latest(engine):
    http, _ = ollama(tags=[DEFAULT_MODEL, EMBED_MODEL.removesuffix(":latest")])
    assert run(ModelPuller(lambda: Session(engine), http).setup())["missing"] == []


def test_pulling_downloads_both_and_chooses_the_writing_model(engine):
    http, pulled = ollama()
    p = ModelPuller(lambda: Session(engine), http)

    async def go():
        p.start(list((await p.setup())["missing"]))
        assert p.state["running"]
        await _finish(p)

    run(go())
    assert pulled == [DEFAULT_MODEL, EMBED_MODEL] and p.state["error"] is None
    assert p.state["done"] == [DEFAULT_MODEL, EMBED_MODEL]
    with Session(engine) as s:
        assert s.get(AppSettings, 1).ai_local_model == DEFAULT_MODEL


def test_an_ollama_error_stops_and_is_shown(engine):
    http, pulled = ollama(pull_lines=lambda name: [{"error": "pull model manifest: file does not exist"}])
    p = ModelPuller(lambda: Session(engine), http)

    async def go():
        p.start([DEFAULT_MODEL, EMBED_MODEL])
        await _finish(p)

    run(go())
    assert pulled == [DEFAULT_MODEL] and "file does not exist" in p.state["error"] and not p.state["running"]


def test_a_stream_that_ends_early_is_an_error(engine):
    http, _ = ollama(pull_lines=lambda name: [{"status": "downloading", "total": 10, "completed": 2}])
    p = ModelPuller(lambda: Session(engine), http)

    async def go():
        p.start([DEFAULT_MODEL])
        await _finish(p)

    run(go())
    assert "stopped before it finished" in p.state["error"]


def test_install_hint_per_system():
    assert install_hint("win32") == "winget install Ollama.Ollama"
    assert "ollama.com" in install_hint("darwin")


def test_pull_api_needs_ollama_running(owner_client):
    from jobapp.local_models import ModelPuller as MP

    http, _ = ollama(running=False)
    owner_client.app.state.model_puller = MP(lambda: None, http)
    assert owner_client.get("/api/connections/ai/local/setup").json()["ollama"] is False
    r = owner_client.post("/api/connections/ai/local/pull")
    assert r.status_code == 503 and "isn't running" in r.json()["detail"]

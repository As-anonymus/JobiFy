"""Set up the local AI from the app: see whether Ollama runs and has the two models JobiFy uses, and have Ollama
download the missing ones (its own /api/pull, on 127.0.0.1). Installing Ollama itself is the owner's step (the
setup scripts offer it); the app never installs programs."""
from __future__ import annotations

import asyncio
import json
import logging
import sys
from collections.abc import Callable

import httpx
from sqlalchemy.orm import Session

from .bank_similar import EMBED_MODEL
from .local_llm import DEFAULT_MODEL
from .models import AppSettings

log = logging.getLogger(__name__)

OLLAMA = "http://127.0.0.1:11434"
# Writing first: it is the one the switch needs; matching works without the second.
REQUIRED = (DEFAULT_MODEL, EMBED_MODEL)
LABELS = {DEFAULT_MODEL: "writing model", EMBED_MODEL: "question-matching model"}
SIZE_TEXT = "about 3.6 GB"
CHECK_TIMEOUT_S = 5.0


def install_hint(platform: str = sys.platform) -> str:
    if platform.startswith("win"):
        return "winget install Ollama.Ollama"
    if platform == "darwin":
        return "Download Ollama from ollama.com/download and open it"
    return "curl -fsSL https://ollama.com/install.sh | sh"


def _tagged(name: str) -> str:
    return name if ":" in name.rsplit("/", 1)[-1] else f"{name}:latest"


class ModelPuller:
    def __init__(self, session_factory: Callable[[], Session], http: httpx.AsyncClient | None = None):
        self._sessions = session_factory
        self._http = http
        self._task: asyncio.Task | None = None
        self.state: dict = {"running": False, "model": None, "label": None, "completed": 0, "total": 0,
                            "done": [], "error": None}

    def _client(self) -> httpx.AsyncClient:
        # Downloads take minutes: no read timeout between progress lines, a short one to connect.
        return self._http or httpx.AsyncClient(timeout=httpx.Timeout(None, connect=CHECK_TIMEOUT_S))

    async def installed(self) -> list[str] | None:
        """The models Ollama has, or None when Ollama isn't running."""
        http = self._http or httpx.AsyncClient(timeout=CHECK_TIMEOUT_S)
        try:
            r = await http.get(f"{OLLAMA}/api/tags")
            r.raise_for_status()
            return [m.get("name", "") for m in r.json().get("models", []) if isinstance(m, dict)]
        except (httpx.HTTPError, ValueError, AttributeError):
            return None
        finally:
            if self._http is None:
                await http.aclose()

    async def setup(self) -> dict:
        names = await self.installed()
        have = {_tagged(n) for n in names or []}
        return {"ollama": names is not None, "missing": [m for m in REQUIRED if _tagged(m) not in have],
                "size": SIZE_TEXT, "install_hint": install_hint(), "pull": dict(self.state)}

    def start(self, missing: list[str]) -> None:
        if self.state["running"] or not missing:
            return
        self.state.update(running=True, error=None, done=[], completed=0, total=0)
        self._task = asyncio.create_task(self._run(list(missing)))

    async def _run(self, missing: list[str]) -> None:
        http = self._client()
        try:
            for name in missing:
                self.state.update(model=name, label=LABELS.get(name, name), completed=0, total=0)
                await self._pull(http, name)
                self.state["done"].append(name)
                if name == DEFAULT_MODEL:
                    self._choose(name)
        except Exception as e:  # noqa: BLE001  (shown to the owner; Retry starts again)
            log.info("model download stopped: %s", e)
            self.state["error"] = str(e) or type(e).__name__
        finally:
            self.state.update(running=False, model=None, label=None)
            if self._http is None:
                await http.aclose()

    async def _pull(self, http: httpx.AsyncClient, name: str) -> None:
        async with http.stream("POST", f"{OLLAMA}/api/pull", json={"model": name, "stream": True}) as r:
            if r.status_code != 200:
                raise RuntimeError(f"Ollama refused the download (HTTP {r.status_code})")
            async for line in r.aiter_lines():
                if not line.strip():
                    continue
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if msg.get("error"):
                    raise RuntimeError(f"Ollama: {msg['error']}")
                if isinstance(msg.get("total"), int) and msg["total"] > 0:
                    self.state.update(total=msg["total"], completed=int(msg.get("completed") or 0))
                if msg.get("status") == "success":
                    return
        raise RuntimeError("The download stopped before it finished")

    def _choose(self, name: str) -> None:
        """The writing model just arrived and none is chosen yet: choose it, so Local works at once."""
        with self._sessions() as session:
            settings = session.get(AppSettings, 1)
            if settings is None:
                settings = AppSettings(id=1)
                session.add(settings)
            if not settings.ai_local_model:
                settings.ai_local_model = name
                session.commit()

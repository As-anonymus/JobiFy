"""The local model on this Mac (Ollama, 127.0.0.1) for small, private jobs: nothing leaves the Mac.
Callers treat None as "not available" and carry on without it."""
from __future__ import annotations

import json

import httpx

CHAT_URL = "http://127.0.0.1:11434/api/chat"
DEFAULT_MODEL = "hf.co/ggml-org/gemma-3-4b-it-GGUF:Q4_K_M"
TIMEOUT_S = 120


async def chat_json(system: str, user: str, model: str | None = None,
                    http: httpx.AsyncClient | None = None) -> dict | None:
    """The model's JSON reply, or None (Ollama not running, model missing, or not JSON)."""
    body = {"model": model or DEFAULT_MODEL, "stream": False, "format": "json",
            "options": {"temperature": 0},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    try:
        if http is not None:
            resp = await http.post(CHAT_URL, json=body, timeout=TIMEOUT_S)
        else:
            async with httpx.AsyncClient() as client:
                resp = await client.post(CHAT_URL, json=body, timeout=TIMEOUT_S)
        if resp.status_code != 200:
            return None
        out = json.loads(resp.json()["message"]["content"])
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return None
    return out if isinstance(out, dict) else None

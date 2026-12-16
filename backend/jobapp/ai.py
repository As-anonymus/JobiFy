"""AI provider client (OpenAI, xAI, Gemini, or a local model on this Mac via Ollama) over plain httpx. The key is only ever sent in a header and
never appears in an exception, log line or response: errors are mapped to fixed safe messages."""
from __future__ import annotations

from urllib.parse import quote

import httpx

from .config import get_secret

PROVIDERS = ("openai", "gemini", "xai")  # online providers, one saved key
LOCAL = "local"  # Ollama on 127.0.0.1: nothing leaves the Mac, no key; switched on beside the online one
TIMEOUT_S = 90.0

_BASES = {
    "openai": "https://api.openai.com/v1",
    "xai": "https://api.x.ai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
    "local": "http://127.0.0.1:11434/v1",
}


class AIError(Exception):
    """Safe to show: the message never contains the key or the provider's response body."""


class AIAuthError(AIError):
    pass


class AIClient:
    def __init__(self, provider: str, key: str, model: str | None = None,
                 http: httpx.AsyncClient | None = None) -> None:
        if provider not in (*PROVIDERS, LOCAL):
            raise AIError("Unknown AI provider")
        self.provider, self._key, self.model = provider, key, model
        # Verification stays on: __main__ already points Python's TLS at the system trust store (jobapp.tls).
        self._http = http

    def __repr__(self) -> str:
        return f"AIClient({self.provider!r}, model={self.model!r})"

    def _headers(self) -> dict[str, str]:
        if self.provider == "gemini":
            return {"x-goog-api-key": self._key}
        if self.provider == LOCAL:
            return {}
        return {"Authorization": f"Bearer {self._key}"}

    async def _request(self, method: str, url: str, **kw) -> dict:
        try:
            if self._http is not None:
                resp = await self._http.request(method, url, headers=self._headers(), timeout=TIMEOUT_S, **kw)
            else:
                async with httpx.AsyncClient(verify=True) as http:
                    resp = await http.request(method, url, headers=self._headers(), timeout=TIMEOUT_S, **kw)
        except httpx.TimeoutException:
            raise AIError("AI took too long") from None
        except UnicodeEncodeError:  # a non-ASCII character pasted into the key
            raise AIAuthError("AI key rejected") from None
        except httpx.HTTPError:
            raise AIError("AI provider error (network)") from None
        if resp.status_code in (401, 403):
            raise AIAuthError("AI key rejected")
        if resp.status_code >= 400:
            raise AIError(f"AI provider error ({resp.status_code})")
        try:
            data = resp.json()
        except ValueError:
            raise AIError(f"AI provider error ({resp.status_code})") from None
        if not isinstance(data, dict):
            raise AIError(f"AI provider error ({resp.status_code})")
        return data

    async def list_models(self) -> list[str]:
        data = await self._request("GET", f"{_BASES[self.provider]}/models")
        try:
            if self.provider == "gemini":
                return sorted(m["name"].removeprefix("models/") for m in data.get("models", [])
                              if "generateContent" in m.get("supportedGenerationMethods", ["generateContent"]))
            return sorted(m["id"] for m in data.get("data", []))
        except (KeyError, TypeError):
            raise AIError("AI provider error (bad reply)") from None

    async def complete(self, system: str, user: str) -> str:
        if not self.model:
            raise AIError("Choose an AI model first")
        base = _BASES[self.provider]
        try:
            if self.provider == "gemini":
                data = await self._request("POST", f"{base}/models/{quote(self.model, safe='')}:generateContent", json={
                    "systemInstruction": {"parts": [{"text": system}]},
                    "contents": [{"role": "user", "parts": [{"text": user}]}]})
                return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
            data = await self._request("POST", f"{base}/chat/completions", json={
                "model": self.model,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
            return data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError, AttributeError):
            raise AIError("AI provider error (bad reply)") from None


def configured_client(session, http: httpx.AsyncClient | None = None, online: bool = False) -> AIClient | None:
    """The AI client in use: Local when switched on, else the saved online provider, model and Keychain
    key; None when neither is set up. online=True: always the online one (loading its model list)."""
    from .models import AppSettings

    settings = session.get(AppSettings, 1)
    if settings is not None and settings.ai_use_local and not online:
        return AIClient(LOCAL, "", settings.ai_local_model, http)
    if settings is None or not settings.ai_provider:
        return None
    try:
        key = get_secret("ai_key")
    except RuntimeError:
        return None
    return AIClient(settings.ai_provider, key, settings.ai_model, http)

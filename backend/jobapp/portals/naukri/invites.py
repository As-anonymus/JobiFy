"""Recruiter-invite classification. parse_invites comes after the owner-supervised probe (field names unknown)."""
from __future__ import annotations

import re
from urllib.parse import urlparse

_URL = re.compile(r"https?://[^\s<>\"')\]]+", re.I)
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
_VERB = re.compile(r"\b(?:send|share|mail|email|forward|revert)\b", re.I)
# The address the request is directed to: "to/at/on/via/with <email>" shortly after the verb.
_DIRECTED = re.compile(r"\b(?:to|at|on|via|with)\s*:?\s*(" + _EMAIL.pattern + ")", re.I)
# "We/I/our team will email you ..." describes what the sender does; it asks nothing of the reader.
_SELF = re.compile(r"\b(?:we|i|our\s+\w+)\b.{0,40}?(?:\bwill\b|\bshall\b|'ll\b)", re.I)


def _mail_request(message: str) -> str | None:
    for sentence in _SENTENCE.split(message):
        for verb in _VERB.finditer(sentence):
            if _SELF.search(sentence[: verb.start()]):
                continue
            directed = _DIRECTED.search(sentence, verb.end(), verb.end() + 140)
            if directed:
                return directed.group(1)
    return None


def _is_form(url: str) -> bool:
    parts = urlparse(url.strip().rstrip(".,;:!?"))
    host = (parts.hostname or "").lower()
    return host == "forms.gle" or (host == "docs.google.com" and parts.path.lower().startswith("/forms"))


def classify(message: str, links: list[str]) -> tuple[str, str | None, str | None]:
    """(kind, form_url, reply_to): a form link wins, then an emailed-details request, else direct.

    A mail request is one sentence asking the reader to send/share/revert to an address in that same
    sentence; reply_to is that address. Links must be absolute URLs: scheme-less links are ignored."""
    message = message or ""
    for url in [*links, *_URL.findall(message)]:
        if _is_form(url):
            return "form", url.strip().rstrip(".,;:!?"), None
    email = _mail_request(message)
    if email:
        return "mail", None, email
    return "direct", None, None

"""Recruiter-invite classification. parse_invites comes after the owner-supervised probe (field names unknown)."""
from __future__ import annotations

import re
from urllib.parse import urlparse

_URL = re.compile(r"https?://[^\s<>\"')\]]+", re.I)
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_REQUEST = re.compile(r"\b(?:send|share|mail|email)\b.{0,40}\b(?:details|resume|cv|following)\b|\brevert with\b",
                      re.I | re.S)


def _is_form(url: str) -> bool:
    parts = urlparse(url.strip().rstrip(".,;:!?"))
    host = (parts.hostname or "").lower()
    return host == "forms.gle" or (host == "docs.google.com" and parts.path.lower().startswith("/forms"))


def classify(message: str, links: list[str]) -> tuple[str, str | None, str | None]:
    """(kind, form_url, reply_to): a form link wins, then an emailed-details request, else direct."""
    message = message or ""
    for url in [*links, *_URL.findall(message)]:
        if _is_form(url):
            return "form", url.strip().rstrip(".,;:!?"), None
    email = _EMAIL.search(message)
    if email and _REQUEST.search(message):
        return "mail", None, email.group(0).rstrip(".")
    return "direct", None, None

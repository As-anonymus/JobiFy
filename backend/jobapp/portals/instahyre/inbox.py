"""Instahyre's Inbox, as its own page loads it (observed live 2026-12-20): the conversation list, then one
conversation's messages. Both are GETs; reading changes nothing on Instahyre and the app never replies."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from html.parser import HTMLParser

from jobapp.portals.instahyre.parse import BASE
from jobapp.portals.text import strip_html

CONVERSATIONS_PATH = "/api/v1/inbox_page/candidate_conversation?limit=10&offset=0"
_COMPANY_TITLE = re.compile(r"^(.*?)\s+-\s+(.+)$")


def messages_path(conv_id: str) -> str:
    return f"/api/v1/resume_modal/emails/message?conv_id={conv_id}"


@dataclass(frozen=True)
class Conversation:
    id: str
    job_id: str
    opportunity_id: str
    company: str
    job_title: str
    key: str  # changes when a new message arrives

    @property
    def url(self) -> str:
        return f"{BASE}/candidate/inbox/{self.job_id}/{self.opportunity_id}/" if self.job_id and self.opportunity_id \
            else f"{BASE}/candidate/inbox/"


@dataclass(frozen=True)
class InboxMessage:
    message_id: str
    conv: Conversation
    sender: str
    subject: str
    text: str
    links: tuple[dict, ...] = field(default_factory=tuple)
    sent_at: datetime | None = None


def _text(v: object) -> str:
    return v.strip() if isinstance(v, str) else (str(v) if isinstance(v, int) and not isinstance(v, bool) else "")


def parse_conversations(body: object) -> list[Conversation]:
    objs = body.get("objects") if isinstance(body, dict) else None
    out = []
    for o in objs if isinstance(objs, list) else []:
        if not isinstance(o, dict) or not _text(o.get("id")):
            continue
        title = _text(o.get("job_title"))  # "Acme Games - Data Scientist"
        m = _COMPANY_TITLE.match(title)
        company, role = (m.group(1), m.group(2)) if m else ("", title)
        out.append(Conversation(
            id=_text(o.get("id")), job_id=_text(o.get("job_id")), opportunity_id=_text(o.get("opportunity_id")),
            company=company, job_title=role,
            key=f"{_text(o.get('latest_msg_at'))}|{_text(o.get('latest_message'))[:200]}"))
    return out


class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[dict] = []
        self._href: str | None = None
        self._parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href, self._parts = dict(attrs).get("href"), []

    def handle_data(self, data):
        if self._href is not None:
            self._parts.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            href = self._href.strip()
            if href.startswith(("https://", "http://")) and all(l["url"] != href for l in self.links):
                self.links.append({"text": " ".join("".join(self._parts).split())[:80] or "Open link", "url": href})
            self._href = None


def links_in(html: str) -> tuple[dict, ...]:
    p = _Links()
    p.feed(html or "")
    p.close()
    return tuple(p.links[:5])


_BREAK = re.compile(r"(?i)<br\s*/?>|</(?:div|p|li|h\d)>")


def plain_text(html: str) -> str:
    """The message's words with its paragraphs kept (one blank-free line each)."""
    lines = (strip_html(part) for part in _BREAK.split(html or ""))
    return "\n".join(line for line in lines if line)


def _when(v: object) -> datetime | None:
    try:
        return datetime.fromisoformat(v) if isinstance(v, str) else None
    except ValueError:
        return None


def parse_messages(body: object, conv: Conversation) -> list[InboxMessage]:
    """The recruiter's messages in one conversation (the owner's own are left out)."""
    objs = body.get("objects") if isinstance(body, dict) else None
    out = []
    for o in objs if isinstance(objs, list) else []:
        if not isinstance(o, dict) or o.get("is_owner") is True or o.get("show_message") is False:
            continue
        mid = _text(o.get("id"))
        if not mid:
            continue
        sender = o.get("from_user") if isinstance(o.get("from_user"), dict) else {}
        html = _text(o.get("content_html"))
        out.append(InboxMessage(
            message_id=mid, conv=conv, sender=_text(sender.get("full_name")), subject=_text(o.get("subject")),
            text=plain_text(html)[:4000], links=links_in(html), sent_at=_when(o.get("created_at_date_time"))))
    return out

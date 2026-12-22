"""Read-only Gmail access, used to pick up Workday account-verification links."""
import asyncio
import base64
import html
import re
import time
from email.utils import getaddresses
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import httpx

from jobapp.config import Settings, delete_secret, get_secret, has_secret

GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://gmail.googleapis.com/gmail/v1/users/me"
REFRESH_SECRET = "gmail_refresh_token"
# Workday's own senders, or a verify-style subject: some tenants (TVH) send from their own domain.
# A week back, so an account made while Gmail was disconnected can still be verified later.
VERIFY_QUERY = ("newer_than:7d (from:(myworkday.com OR myworkdayjobs.com OR workday.com) "
                "OR subject:(verify OR activate OR confirm OR validate))")
VERIFY_WORDS = ("verify", "activate", "confirm", "validate")


class GmailNotConnected(Exception):
    """No usable Gmail refresh token (never connected, expired, or access revoked)."""


class GmailSendForbidden(Exception):
    """Gmail refused to send (403): the connection was made without the gmail.send permission."""


class GmailClient:
    def __init__(self, client_id: str, client_secret_getter: Callable[[], str],
                 refresh_token_getter: Callable[[], str], http: httpx.AsyncClient):
        self._client_id = client_id
        self._secret = client_secret_getter
        self._refresh = refresh_token_getter
        self._http = http
        self._token: str | None = None
        self._expires_at = 0.0
        self._messages: dict[str, dict] = {}
        self._email: str | None = None

    async def _access_token(self) -> str:
        if self._token and time.monotonic() < self._expires_at - 60:
            return self._token
        try:
            refresh_token = self._refresh()
        except RuntimeError as exc:
            raise GmailNotConnected("Gmail is not connected") from exc
        r = await self._http.post(TOKEN_URL, data={
            "grant_type": "refresh_token", "refresh_token": refresh_token,
            "client_id": self._client_id, "client_secret": self._secret()})
        if r.status_code == 400 and _error(r) == "invalid_grant":
            self._token = None
            delete_secret(REFRESH_SECRET)  # revoked or expired: report not connected from now on
            raise GmailNotConnected("Gmail access expired or was revoked; connect Gmail again")
        r.raise_for_status()
        data = r.json()
        self._token = data["access_token"]
        self._expires_at = time.monotonic() + float(data.get("expires_in", 3600))
        return self._token

    async def _get(self, path: str, params: dict) -> dict:
        for attempt in (1, 2):
            token = await self._access_token()
            r = await self._http.get(f"{API}{path}", params=params, headers={"Authorization": f"Bearer {token}"})
            if r.status_code != 401:
                break
            self._token = None
            if attempt == 2:
                raise GmailNotConnected("Gmail rejected the access token; connect Gmail again")
        r.raise_for_status()
        return r.json()

    async def _post(self, path: str, body: dict) -> httpx.Response:
        for attempt in (1, 2):
            token = await self._access_token()
            r = await self._http.post(f"{API}{path}", json=body, headers={"Authorization": f"Bearer {token}"})
            if r.status_code != 401:
                return r
            self._token = None
            if attempt == 2:
                raise GmailNotConnected("Gmail rejected the access token; connect Gmail again")
        raise AssertionError("unreachable")

    async def send(self, raw: bytes, thread_id: str | None = None) -> tuple[str, str]:
        """Send an RFC 822 message; returns (gmail id, thread id). 403 raises GmailSendForbidden."""
        body: dict = {"raw": base64.urlsafe_b64encode(raw).decode()}
        if thread_id:
            body["threadId"] = thread_id
        r = await self._post("/messages/send", body)
        if r.status_code == 403:
            raise GmailSendForbidden("Gmail did not allow sending; reconnect Gmail to grant send access")
        r.raise_for_status()
        data = r.json()
        return data["id"], data.get("threadId") or thread_id or ""

    async def thread(self, thread_id: str) -> list[dict]:
        data = await self._get(f"/threads/{thread_id}", {"format": "metadata",
                                                         "metadataHeaders": ["From", "Message-ID"]})
        out = []
        for m in data.get("messages", []):
            headers = {h["name"].lower(): h["value"] for h in (m.get("payload") or {}).get("headers", [])}
            out.append({"from": headers.get("from", ""), "snippet": html.unescape(m.get("snippet", "")),
                        "internal_date": datetime.fromtimestamp(int(m.get("internalDate", 0)) / 1000, tz=timezone.utc),
                        "message_id": headers.get("message-id", "")})
        return out

    async def profile_email(self) -> str:
        if self._email is None:
            self._email = str((await self._get("/profile", {})).get("emailAddress", ""))
        return self._email

    async def search(self, q: str, max_results: int = 10) -> list[str]:
        data = await self._get("/messages", {"q": q, "maxResults": max_results})
        return [m["id"] for m in data.get("messages", [])]

    async def _message(self, msg_id: str) -> dict:
        if msg_id not in self._messages:
            self._messages[msg_id] = await self._get(f"/messages/{msg_id}", {"format": "full"})
        return self._messages[msg_id]

    async def get_text(self, msg_id: str) -> tuple[str, str, str]:
        payload = (await self._message(msg_id)).get("payload", {})
        headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
        chunks: list[str] = []
        _collect(payload, chunks)
        return headers.get("from", ""), headers.get("subject", ""), "\n".join(chunks)

    async def internal_date(self, msg_id: str) -> datetime:
        ms = int((await self._message(msg_id)).get("internalDate", 0))
        return datetime.fromtimestamp(ms / 1000, tz=timezone.utc)


def gmail_connected() -> bool:
    from jobapp.gmail_imap import APP_PASSWORD_SECRET

    return has_secret(REFRESH_SECRET) or has_secret(APP_PASSWORD_SECRET)


def build_gmail_client(settings: Settings, http: httpx.AsyncClient):
    """The production client: secrets come from the Keychain. Raises GmailNotConnected without one. An app password
    (jobapp.gmail_imap) answers the same calls as the Google sign-in and is used when there is no Google token."""
    from jobapp.gmail_imap import APP_PASSWORD_SECRET, shared_client

    if not has_secret(REFRESH_SECRET) and has_secret(APP_PASSWORD_SECRET) and settings.owner_email:
        return shared_client(settings.owner_email, get_secret(APP_PASSWORD_SECRET))
    try:
        get_secret(REFRESH_SECRET)
    except RuntimeError as exc:
        raise GmailNotConnected("Gmail is not connected") from exc
    return GmailClient(settings.google_client_id, lambda: get_secret("google_client_secret"),
                       lambda: get_secret(REFRESH_SECRET), http)


WORKDAY_SENDER_DOMAINS = ("myworkday.com", "myworkdayjobs.com", "workday.com")


def _sender_domain(from_header: str) -> str | None:
    addrs = getaddresses([from_header])
    if len(addrs) != 1 or "@" not in addrs[0][1]:
        return None
    return addrs[0][1].rsplit("@", 1)[1].lower()


def _sender_ok(from_header: str) -> bool:
    domain = _sender_domain(from_header)
    return domain is not None and any(domain == d or domain.endswith("." + d) for d in WORKDAY_SENDER_DOMAINS)


def _company_sender(from_header: str, host: str) -> bool:
    """The company's own domain (tvh.com, mail.tvh.com) for careers host tvh.wd3.myworkdayjobs.com.
    Its mail counts only for links on that exact host (find_verification_link)."""
    m = _TENANT_HOST.match(host or "")
    domain = _sender_domain(from_header)
    if not m or not domain:
        return False
    labels = domain.split(".")
    return len(labels) >= 2 and labels[-2] == m.group(1).lower()


def _error(r: httpx.Response) -> str:
    try:
        return str(r.json().get("error", ""))
    except ValueError:
        return ""


def _collect(part: dict, out: list[str]) -> None:
    if part.get("mimeType") in ("text/plain", "text/html"):
        data = (part.get("body") or {}).get("data")
        if data:
            out.append(base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace"))
    for sub in part.get("parts", []) or []:
        _collect(sub, out)


_URL = re.compile(r"https?://[^\s<>\"'\\)\]]+")


def extract_workday_links(body: str, host: str) -> list[str]:
    host = host.lower()
    seen: list[str] = []
    for raw in _URL.findall(html.unescape(body)):
        url = raw.rstrip(".,;:!?")
        parts = urlsplit(url)
        h = (parts.hostname or "").lower()
        if parts.scheme != "https":
            continue
        if h == host or h.endswith(".myworkdayjobs.com") or h.endswith(".myworkday.com"):
            if url not in seen:
                seen.append(url)
    return seen


_TENANT_HOST = re.compile(r"^([a-z0-9-]+)\.wd\d+\.myworkdayjobs\.com$", re.I)


def link_for_tenant(link: str, host: str, tenant: str | None = None) -> bool:
    """The link belongs to this careers site: same host, or a myworkday.com host whose path names
    the tenant (/<tenant>/). Another tenant's verification link is never used."""
    parts = urlsplit(link)
    h = (parts.hostname or "").lower()
    if h == host.lower():
        return True
    if tenant is None:
        m = _TENANT_HOST.match(host)
        tenant = m.group(1) if m else None
    on_myworkday = h == "myworkday.com" or h.endswith(".myworkday.com")
    return bool(tenant) and on_myworkday and f"/{tenant.lower()}/" in parts.path.lower() + "/"


async def find_verification_link(client, host: str, since: datetime, timeout_s: float = 180,
                                 poll_s: float = 10, sleep=asyncio.sleep, tenant: str | None = None) -> str | None:
    """The newest-first verification link for `host` in Workday mail received since `since`, waiting
    up to `timeout_s`. Only links of this careers site count (link_for_tenant)."""
    if since.tzinfo is None:
        since = since.replace(tzinfo=timezone.utc)
    waited = 0.0
    while True:
        for msg_id in await client.search(VERIFY_QUERY, 20):
            if await client.internal_date(msg_id) < since:
                continue
            sender, _, body = await client.get_text(msg_id)
            workday = _sender_ok(sender)
            if not workday and not _company_sender(sender, host):
                continue
            for link in extract_workday_links(body, host):
                if not link_for_tenant(link, host, tenant):
                    continue
                if not workday and (urlsplit(link).hostname or "").lower() != host.lower():
                    continue  # the company's own mail: only its exact careers host
                parts = urlsplit(link)
                if any(w in f"{parts.path}?{parts.query}".lower() for w in VERIFY_WORDS):
                    return link
        if waited >= timeout_s:
            return None
        await sleep(poll_s)
        waited += poll_s


GREENHOUSE_SENDER_DOMAINS = ("greenhouse-mail.io", "greenhouse.io")
# Mail times can be whole seconds and the sender's clock may lag: a code mailed for this submit can be stamped
# a moment before the click (live NiCE 2026-12-14: 13:12:42.000 for a click at 13:12:42.x). Attempts are
# minutes apart, so this slack never reaches an earlier attempt's code.
GREENHOUSE_CODE_SLACK = timedelta(seconds=30)
GREENHOUSE_CODE_QUERY = "newer_than:1d from:(greenhouse-mail.io OR greenhouse.io) \"security code\""
_GH_CODE = (re.compile(r"security code field on your application[^:]{0,80}:\s*([A-Za-z0-9]{6,12})\b", re.I),
            re.compile(r"security code[^:\n]{0,60}:\s*([A-Za-z0-9]{6,12})\b", re.I))


def _greenhouse_sender(from_header: str) -> bool:
    domain = _sender_domain(from_header)
    return domain is not None and any(domain == d or domain.endswith("." + d) for d in GREENHOUSE_SENDER_DOMAINS)


async def find_greenhouse_code(client, company: str | tuple[str, ...], since: datetime, timeout_s: float = 180,
                               poll_s: float = 10, sleep=asyncio.sleep) -> str | None:
    """The security code Greenhouse mailed for an application to `company` since `since` (the submit
    click), waiting up to `timeout_s`. Only Greenhouse's own senders, only mail naming the company
    (any of its names: the job's own spelling and the board's may differ)."""
    if since.tzinfo is None:
        since = since.replace(tzinfo=timezone.utc)
    names = (company,) if isinstance(company, str) else tuple(company)
    wants = [w for w in (re.sub(r"\s+", " ", n or "").strip().lower() for n in names) if len(w) >= 2]
    waited = 0.0
    earliest = since - GREENHOUSE_CODE_SLACK
    while True:
        dated = [(await client.internal_date(m), m) for m in await client.search(GREENHOUSE_CODE_QUERY, 10)]
        for at, msg_id in sorted(dated, key=lambda d: d[0], reverse=True):  # newest first
            if at < earliest:
                continue
            sender, subject, body = await client.get_text(msg_id)
            if not _greenhouse_sender(sender):
                continue
            text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", body)))
            haystack = f"{subject} {text}".lower()
            if not any(w in haystack for w in wants):
                continue
            for pattern in _GH_CODE:
                m = pattern.search(text)
                if m:
                    return m.group(1)
        if waited >= timeout_s:
            return None
        await sleep(poll_s)
        waited += poll_s

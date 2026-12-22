"""Gmail through an app password (IMAP to read, SMTP to send): the same calls as gmail.GmailClient, no Google Cloud.

Gmail's IMAP speaks Gmail's own search and ids (X-GM-RAW, X-GM-MSGID, X-GM-THRID), so ids are the same ones the
Gmail API gives. Mail is only ever peeked at: nothing is marked read, moved or deleted."""
from __future__ import annotations

import asyncio
import email
import email.policy
import imaplib
import re
import smtplib
import ssl
import threading
import time
from collections.abc import Callable
from datetime import datetime, timezone

import httpx

from jobapp.config import delete_secret
from jobapp.gmail import GmailNotConnected

IMAP_HOST, SMTP_HOST = "imap.gmail.com", "smtp.gmail.com"
APP_PASSWORD_SECRET = "gmail_app_password"
TIMEOUT_S = 30
IDLE_S = 60  # an older connection is checked before it is used
MAX_BYTES = 2_000_000  # of one mail: text comes first, a long attachment is cut
SNIPPET_BYTES = 30_000
BY_MESSAGE_ID = "rfc822:"  # a sent mail Gmail hadn't indexed yet is known by its Message-ID


class GmailSendUncertain(Exception):
    """The connection dropped after the mail was handed over: it may have been sent, so never send it again."""


def _offline(exc: Exception) -> httpx.ConnectError:
    return httpx.ConnectError(f"Gmail could not be reached ({type(exc).__name__})")


def _refused(code: int, text: str) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", f"https://{SMTP_HOST}")
    return httpx.HTTPStatusError(text, request=request, response=httpx.Response(code, request=request))


def _text(msg: email.message.EmailMessage) -> str:
    chunks = []
    for part in msg.walk():
        if part.get_content_type() in ("text/plain", "text/html") and not part.is_multipart():
            raw = part.get_payload(decode=True) or b""
            try:
                chunks.append(raw.decode(part.get_content_charset() or "utf-8", "replace"))
            except LookupError:  # a character set Python doesn't know
                chunks.append(raw.decode("utf-8", "replace"))
    return "\n".join(chunks)


def _parse(raw: bytes) -> email.message.EmailMessage:
    return email.message_from_bytes(raw, policy=email.policy.default)


def _header(msg: email.message.EmailMessage, name: str) -> str:
    try:
        return str(msg.get(name, ""))
    except Exception:  # a header the strict parser can't read
        return ""


class ImapGmail:
    def __init__(self, address: str, password: Callable[[], str], *,
                 imap: Callable = imaplib.IMAP4_SSL, smtp: Callable = smtplib.SMTP_SSL):
        self._address, self._password = address, password
        self._imap_factory, self._smtp_factory = imap, smtp
        self._conn = None
        self._used = 0.0
        self._lock = threading.Lock()
        self._uids: dict[str, bytes] = {}
        self._mails: dict[str, tuple[datetime, str, str, str]] = {}

    # ---- connection (always inside the lock, in a worker thread) --------------------------------------------
    def _secret(self) -> str:
        try:
            return self._password()
        except RuntimeError as exc:
            raise GmailNotConnected("Gmail is not connected") from exc

    def _connect(self):
        password = self._secret()
        conn = self._imap_factory(IMAP_HOST, 993, ssl_context=ssl.create_default_context(), timeout=TIMEOUT_S)
        try:
            try:
                conn.login(self._address, password)
            except imaplib.IMAP4.abort:
                raise
            except imaplib.IMAP4.error as exc:
                if "AUTHENTICATIONFAILED" in str(exc).upper():
                    raise GmailNotConnected("Gmail refused the app password") from None
                raise httpx.ConnectError("Gmail refused the sign-in for now") from None
            conn.select(self._all_mail(conn), readonly=True)
            if conn.state != "SELECTED":
                conn.select("INBOX", readonly=True)
        except BaseException:
            self._close(conn)
            raise
        self._uids.clear()  # uids belong to the mailbox this connection opened
        return conn

    @staticmethod
    def _all_mail(conn) -> str:
        """The All Mail folder by its role (its name follows the account's language); Inbox when it is hidden."""
        _, rows = conn.list()
        for row in rows or []:
            line = row.decode("ascii", "replace") if isinstance(row, bytes) else ""
            m = re.match(r'\((?P<flags>[^)]*)\) (?:"[^"]*"|NIL) (?P<name>.+)$', line)
            if m and "\\All" in m["flags"].split():
                return m["name"]
        return "INBOX"

    @staticmethod
    def _close(conn) -> None:
        try:
            conn.shutdown()
        except Exception:
            pass

    def _with_mailbox(self, work: Callable):
        with self._lock:
            for attempt in (1, 2):
                try:
                    if self._conn is not None and time.monotonic() - self._used > IDLE_S:
                        self._conn.noop()
                    if self._conn is None:
                        self._conn = self._connect()
                    result = work(self._conn)
                    self._used = time.monotonic()
                    return result
                except (imaplib.IMAP4.abort, OSError) as exc:  # a dropped connection: once more on a new one
                    if self._conn is not None:
                        self._close(self._conn)
                        self._conn = None
                    if attempt == 2:
                        raise _offline(exc) from None
                except imaplib.IMAP4.error as exc:
                    raise httpx.ReadError(f"Gmail could not answer ({type(exc).__name__})") from None

    async def _run(self, work: Callable):
        try:
            return await asyncio.to_thread(self._with_mailbox, work)
        except GmailNotConnected as exc:
            if "refused the app password" in str(exc):
                delete_secret(APP_PASSWORD_SECRET)  # revoked: report not connected from now on
            raise

    # ---- reading ---------------------------------------------------------------------------------------------
    @staticmethod
    def _find(conn, *criteria: str) -> list[bytes]:
        _, data = conn.uid("SEARCH", *criteria)
        return (data[0] or b"").split() if data else []

    @classmethod
    def _raw(cls, conn, query: str) -> list[bytes]:
        quoted = '"' + query.replace("\\", "\\\\").replace('"', '\\"') + '"'
        return cls._find(conn, "X-GM-RAW", quoted)

    @staticmethod
    def _fetch(conn, uids: list[bytes], what: str) -> list[tuple[str, bytes]]:
        """(the reply's own text, the mail's bytes) for each mail."""
        if not uids:
            return []
        _, data = conn.uid("FETCH", b",".join(uids).decode(), what)
        out, i = [], 0
        rows = data or []
        while i < len(rows):
            row = rows[i]
            if isinstance(row, tuple):
                tail = rows[i + 1] if i + 1 < len(rows) and isinstance(rows[i + 1], bytes) else b""
                out.append(((row[0] + b" " + tail).decode("ascii", "replace"), row[1]))
                i += 2 if tail else 1
                continue
            if isinstance(row, bytes):
                out.append((row.decode("ascii", "replace"), b""))
            i += 1
        return out

    @staticmethod
    def _number(meta: str, name: str) -> str:
        m = re.search(rf"\b{name} (\d+)", meta)
        return m.group(1) if m else ""

    @staticmethod
    def _date(meta: str) -> datetime:
        parts = imaplib.Internaldate2tuple(meta.encode("ascii", "replace"))
        return datetime.fromtimestamp(time.mktime(parts) if parts else 0, tz=timezone.utc)

    async def search(self, q: str, max_results: int = 10) -> list[str]:
        def work(conn):
            uids = self._raw(conn, q)[-max_results:]
            found = {}
            for meta, _ in self._fetch(conn, uids, "(UID X-GM-MSGID)"):
                uid, number = self._number(meta, "UID"), self._number(meta, "X-GM-MSGID")
                if uid and number:
                    found[int(uid)] = f"{int(number):x}"
                    self._uids[found[int(uid)]] = uid.encode()
            return [found[u] for u in sorted(found, reverse=True)]  # newest first, like the Gmail API

        return await self._run(work)

    async def _mail(self, msg_id: str) -> tuple[datetime, str, str, str]:
        if msg_id not in self._mails:
            def work(conn):
                uid = self._uids.get(msg_id)
                uids = [uid] if uid else self._find(conn, "X-GM-MSGID", str(int(msg_id, 16)))
                rows = self._fetch(conn, uids[:1], f"(INTERNALDATE BODY.PEEK[]<0.{MAX_BYTES}>)")
                if not rows:
                    raise httpx.ReadError("That mail is no longer in Gmail")
                meta, raw = rows[0]
                msg = _parse(raw)
                return self._date(meta), _header(msg, "From"), _header(msg, "Subject"), _text(msg)

            mail = await self._run(work)
            if len(self._mails) > 500:
                self._mails.clear()
            self._mails[msg_id] = mail
        return self._mails[msg_id]

    async def get_text(self, msg_id: str) -> tuple[str, str, str]:
        _, sender, subject, body = await self._mail(msg_id)
        return sender, subject, body

    async def internal_date(self, msg_id: str) -> datetime:
        return (await self._mail(msg_id))[0]

    async def profile_email(self) -> str:
        return self._address

    async def thread(self, thread_id: str) -> list[dict]:
        def work(conn):
            number = thread_id
            if thread_id.startswith(BY_MESSAGE_ID):
                number = self._ids_of(conn, thread_id.removeprefix(BY_MESSAGE_ID))[1]
                if not number:
                    return []
            uids = self._find(conn, "X-GM-THRID", str(int(number, 16)))
            out = []
            for meta, raw in self._fetch(conn, uids, f"(INTERNALDATE BODY.PEEK[]<0.{SNIPPET_BYTES}>)"):
                msg = _parse(raw)
                words = re.sub(r"<(style|script)\b.*?</\1>|<[^>]+>", " ", _text(msg), flags=re.S | re.I)
                out.append({"from": _header(msg, "From"), "snippet": re.sub(r"\s+", " ", words).strip()[:200],
                            "internal_date": self._date(meta), "message_id": _header(msg, "Message-ID")})
            return out

        return await self._run(work)

    def _ids_of(self, conn, message_id: str) -> tuple[str, str]:
        conn.noop()  # lets this connection see mail that has just arrived
        for meta, _ in self._fetch(conn, self._raw(conn, f"rfc822msgid:{message_id.strip('<> ')}")[-1:],
                                   "(X-GM-MSGID X-GM-THRID)"):
            number, thread = self._number(meta, "X-GM-MSGID"), self._number(meta, "X-GM-THRID")
            if number and thread:
                return f"{int(number):x}", f"{int(thread):x}"
        return "", ""

    # ---- sending ---------------------------------------------------------------------------------------------
    def _send(self, raw: bytes, to: str) -> None:
        password = self._secret()
        try:
            smtp = self._smtp_factory(SMTP_HOST, 465, context=ssl.create_default_context(), timeout=TIMEOUT_S)
        except (OSError, smtplib.SMTPException) as exc:
            raise _offline(exc) from None
        try:
            try:
                smtp.login(self._address, password)
                code, text = smtp.mail(self._address)
                if code == 250:
                    code, text = smtp.rcpt(to)
            except smtplib.SMTPAuthenticationError:
                raise GmailNotConnected("Gmail did not accept the sign-in for sending") from None
            except (OSError, smtplib.SMTPException) as exc:
                raise _offline(exc) from None  # nothing was handed over yet
            if code not in (250, 251):
                raise self._smtp_refusal(code, text)
            try:
                code, text = smtp.data(re.sub(rb"\r?\n", b"\r\n", raw))
            except smtplib.SMTPDataError as exc:
                raise self._smtp_refusal(exc.smtp_code, exc.smtp_error) from None
            except (OSError, smtplib.SMTPException) as exc:
                raise GmailSendUncertain(f"The connection dropped while sending ({type(exc).__name__})") from None
            if code != 250:
                raise self._smtp_refusal(code, text)
        finally:
            try:
                smtp.close()
            except Exception:
                pass

    @staticmethod
    def _smtp_refusal(code: int, text: bytes) -> httpx.HTTPStatusError:
        words = text.decode("ascii", "replace") if isinstance(text, bytes) else str(text)
        if code < 500 or "5.4.5" in words:  # busy, or today's sending limit: later, not never
            return _refused(429, "Gmail is limiting mail right now")
        return _refused(400, "Gmail rejected the message")

    async def send(self, raw: bytes, thread_id: str | None = None) -> tuple[str, str]:
        """Send once; returns (gmail id, thread id). The reply headers in the message keep it in its thread."""
        msg = _parse(raw)
        message_id = _header(msg, "Message-ID")
        to = msg["To"].addresses[0].addr_spec
        await asyncio.to_thread(self._send, raw, to)
        # Sent. From here on nothing may raise: an error would look like a mail that didn't go.
        for wait in (0, 2, 4):
            await asyncio.sleep(wait)
            try:
                found = await self._run(lambda conn: self._ids_of(conn, message_id))
            except Exception:
                continue
            if found[0]:
                return found
        return "", thread_id or f"{BY_MESSAGE_ID}{message_id}"

    async def check(self) -> None:
        """Sign in once: raises GmailNotConnected for a wrong password, httpx.TransportError when unreachable."""
        await asyncio.to_thread(self._with_mailbox, lambda conn: conn.noop())

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._close(self._conn)
                self._conn = None


_shared: tuple[str, str, ImapGmail] | None = None


def shared_client(address: str, password: str) -> ImapGmail:
    """One signed-in connection for the whole app (Gmail allows few), replaced when the password changes."""
    global _shared
    if _shared is None or _shared[:2] != (address, password):
        if _shared is not None:
            threading.Thread(target=_shared[2].close, daemon=True).start()
        _shared = (address, password, ImapGmail(address, lambda: password))
    return _shared[2]

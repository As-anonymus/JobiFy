"""Web Push: VAPID keys, quiet hours, per-kind grouping and sending.

Payloads carry only {title, body, url}: a company and role at most, never answers, emails or tokenised URLs.
The VAPID private key lives only in Keychain. Subscription endpoints and keys are never logged.
"""
from __future__ import annotations

import base64
import json
import logging
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timedelta

from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import config
from .models import PortalSettings, PushSubscription
from .pacing import is_active
from .timeutil import now_utc

log = logging.getLogger(__name__)

SECRET_NAME = "webpush_vapid_private"
VAPID_SUB = "mailto:jobapp@example.com"
GROUP_WINDOW = timedelta(minutes=10)
QUIET_HOURS = PortalSettings(active_start="09:00", active_end="21:00")  # transient, never persisted

# kind -> (summary title, summary text for n events, url)
SUMMARIES = {  # text: (one, many)
    "needs_answer": ("Jobs need answers", ("1 more job needs answers", "{n} jobs need answers"), "/review?seg=needs"),
    "needs_login": ("Login needed", ("1 more portal needs a login", "{n} portals need a login"), "/"),
    "applied": ("Applications sent", ("1 more application sent", "{n} applications sent"), "/tracker"),
    "sent_back": ("Sent back to Review", ("1 more job sent back", "{n} jobs sent back"), "/review"),
    "reply": ("New replies", ("1 new reply", "{n} new replies"), "/tracker/mail"),
    "message": ("New messages", ("1 more recruiter message", "{n} new recruiter messages"), "/"),
}


def _count(text: tuple[str, str], n: int) -> str:
    return text[0] if n == 1 else text[1].format(n=n)


class PushError(Exception):
    """A push service refused a send; `status` is its HTTP status (None when it never answered)."""

    def __init__(self, status: int | None):
        super().__init__(f"push failed ({status})")
        self.status = status


Sender = Callable[[dict, str, Vapid], None]


def _default_sender(subscription: dict, payload: str, vapid: Vapid) -> None:
    from pywebpush import WebPushException, webpush

    try:  # TLS verification stays on; jobapp.tls points Python at the system trust store
        webpush(subscription_info=subscription, data=payload, vapid_private_key=vapid,
                vapid_claims={"sub": VAPID_SUB}, ttl=3600, timeout=15)
    except WebPushException as exc:
        raise PushError(getattr(exc.response, "status_code", None)) from None
    except Exception:
        raise PushError(None) from None


_sender: Sender = _default_sender
_session_factory: Callable[[], Session] | None = None
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="push")
_lock = threading.Lock()
_groups: dict[str, dict] = {}  # kind -> {"start": datetime, "folded": int}


def configure(session_factory: Callable[[], Session] | None) -> None:
    global _session_factory
    _session_factory = session_factory


def reset() -> None:
    """Forget grouping state (tests)."""
    with _lock:
        for group in _groups.values():
            if group.get("timer"):
                group["timer"].cancel()
        _groups.clear()


# --- VAPID -----------------------------------------------------------------------------------------------

def _vapid() -> Vapid:
    try:
        return Vapid.from_pem(config.get_secret(SECRET_NAME).encode())
    except RuntimeError:
        pass
    vapid = Vapid()
    vapid.generate_keys()
    config.set_secret(SECRET_NAME, vapid.private_pem().decode())
    return vapid


def public_key() -> str:
    """The base64url (unpadded) uncompressed public key the browser subscribes with."""
    raw = _vapid().public_key.public_bytes(serialization.Encoding.X962,
                                           serialization.PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


# --- sending ---------------------------------------------------------------------------------------------

def _payload(title: str, body: str, url: str) -> str:
    if not url.startswith("/") or url.startswith("//"):
        url = "/"
    return json.dumps({"title": title[:80], "body": body[:140], "url": url[:200]})


def send_all(payload: str) -> int:
    """Send to every subscription; returns how many accepted. A 404/410 deletes that subscription; any
    other failure leaves it, and one failure never stops the rest."""
    if _session_factory is None:
        return 0
    with _session_factory() as session:
        subs = [(s.endpoint, s.p256dh, s.auth) for s in session.scalars(select(PushSubscription)).all()]
    if not subs:
        return 0
    vapid = _vapid()
    sent, gone = 0, []
    for endpoint, p256dh, auth in subs:
        try:
            _sender({"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}}, payload, vapid)
            sent += 1
        except PushError as exc:
            if exc.status in (404, 410):
                gone.append(endpoint)
            log.warning("push send failed (status %s)", exc.status)
        except Exception:
            log.warning("push send failed")
    if gone:
        with _session_factory() as session:
            session.execute(delete(PushSubscription).where(PushSubscription.endpoint.in_(gone)))
            session.commit()
    return sent


def _decide(kind: str, title: str, body: str, url: str, now: datetime) -> tuple[str, str, str] | None:
    """Apply grouping: the first event of a kind sends; later ones in the next 10 minutes fold silently; the
    first event after the window sends a summary of everything folded plus itself."""
    with _lock:
        group = _groups.get(kind)
        if group is None or now - group["start"] >= GROUP_WINDOW:
            folded = group["folded"] if group else 0
            if group and group.get("timer"):
                group["timer"].cancel()
            _groups[kind] = {"start": now, "folded": 0, "timer": None}
            if folded and kind in SUMMARIES:
                s_title, s_text, s_url = SUMMARIES[kind]
                return s_title, _count(s_text, folded + 1), s_url
            return title, body, url
        group["folded"] += 1
        if group["timer"] is None:  # one flush per window, at its end
            delay = (group["start"] + GROUP_WINDOW - now).total_seconds()
            group["timer"] = threading.Timer(delay, _flush, args=[kind])
            group["timer"].daemon = True
            group["timer"].start()
        return None


def _flush(kind: str, now: datetime | None = None) -> Future | None:
    """The window ended: send the summary of what was folded, even if no later event arrives. In quiet
    hours it is dropped like any other event."""
    try:
        now = now or now_utc()
        with _lock:
            group = _groups.get(kind)
            if group is None or group["folded"] == 0 or now - group["start"] < GROUP_WINDOW:
                return None
            folded = group["folded"]
            _groups[kind] = {"start": now, "folded": 0, "timer": None}
        if not is_active(QUIET_HOURS, now) or kind not in SUMMARIES:
            return None
        s_title, s_text, s_url = SUMMARIES[kind]
        return _executor.submit(_safe_send_all, _payload(s_title, _count(s_text, folded), s_url))
    except Exception:
        log.warning("push flush failed")
        return None


def notify(kind: str, title: str, body: str, url: str = "/", *, now: datetime | None = None) -> Future | None:
    """Fire-and-forget push for an event. Never raises. Quiet hours drop the event; sending is off-loop."""
    try:
        now = now or now_utc()
        if not is_active(QUIET_HOURS, now):
            return None
        decided = _decide(kind, title, body, url, now)
        if decided is None:
            return None
        payload = _payload(*decided)
        return _executor.submit(_safe_send_all, payload)
    except Exception:
        log.warning("push notify failed")
        return None


def _safe_send_all(payload: str) -> int:
    try:
        return send_all(payload)
    except Exception:
        log.warning("push send failed")
        return 0


def send_test() -> int:
    """The Settings test button: ignores quiet hours and grouping."""
    return send_all(_payload("Test notification", "Push notifications are working.", "/"))

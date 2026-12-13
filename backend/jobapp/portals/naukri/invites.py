"""Recruiter invites: classify a message and parse the Naukri inbox list (docs/naukri-invites-notes.md)."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.parse import urlparse

from jobapp.portals.base import InviteInfo, JobPosting
from jobapp.portals.naukri import selectors as S
from jobapp.portals.text import parse_work_mode, strip_html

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


# "share the following details", "the details below", "below details" (ruling R6): the request names a
# list of details; the address may then sit only in the signature.
_DETAILS = re.compile(r"\b(?:following\s+details|details\s+below|below\s+details)\b", re.I)


def _details_request(message: str) -> bool:
    for sentence in _SENTENCE.split(message):
        for verb in _VERB.finditer(sentence):
            if _SELF.search(sentence[: verb.start()]):
                continue
            if _DETAILS.search(sentence, verb.end(), verb.end() + 140):
                return True
    return False


def _only_email(message: str) -> str | None:
    found: dict[str, str] = {}
    for m in _EMAIL.findall(message):
        found.setdefault(m.lower(), m)
    return next(iter(found.values())) if len(found) == 1 else None


def _is_form(url: str) -> bool:
    url = url.strip().rstrip(".,;:!?")
    if "\\" in url:  # a browser reads a backslash as a slash: the real host differs from urlparse's
        return False
    parts = urlparse(url)
    if "@" in parts.netloc:
        return False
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
    if _details_request(message) and (only := _only_email(message)):
        return "mail", None, only
    return "direct", None, None


# --- Inbox list -> postings ---

INBOX_URL = S.INBOX_URL
_HREF = re.compile(r"""href\s*=\s*["']([^"']+)["']""", re.I)
_TIME_FORMATS = ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z")


def _str(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _int(value) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return None


def _posted_at(value) -> datetime | None:
    text = _str(value)
    for fmt in _TIME_FORMATS:
        try:
            at = datetime.strptime(text, fmt)
        except ValueError:
            continue
        return at if at.tzinfo else at.replace(tzinfo=timezone.utc)
    try:
        at = datetime.fromisoformat(text)
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def _salary_text(details: dict, misc: dict) -> str:
    ctc = details.get("jobCtc")
    if misc.get("hidesalary") or not isinstance(ctc, dict):
        return "Not disclosed"
    shown = _str(misc.get("salary"))
    if shown:
        return shown
    try:
        return f"{float(ctc['minimum']):g}-{float(ctc['maximum']):g} Lacs PA"
    except (KeyError, TypeError, ValueError):
        return "Not disclosed"


def skip_reason(item: dict) -> str | None:
    """Why an inbox item is not taken as a new invite (for the scan log), or None when it is."""
    if item.get("isApplied"):
        return "applied"
    if item.get("messageType") != "recruiterMail":
        return f"type {_str(item.get('messageType')) or 'missing'}"
    details = item.get("jobDetails") or {}
    raw_id = (details.get("applyUrlData") or {}).get("jobId")
    if isinstance(raw_id, bool) or not isinstance(raw_id, (str, int)) or not str(raw_id).strip():
        return "no job id"
    if not _str(details.get("jobTitle")):
        return "no title"
    return None


def _parse_invite(item: dict) -> JobPosting | None:
    if item.get("isApplied") or item.get("messageType") != "recruiterMail":
        return None
    details = item.get("jobDetails") or {}
    misc = details.get("miscJobDetails") or {}
    raw_id = (details.get("applyUrlData") or {}).get("jobId")
    if isinstance(raw_id, bool) or not isinstance(raw_id, (str, int)) or not str(raw_id).strip():
        return None
    title = _str(details.get("jobTitle"))
    if not title:
        return None
    company = (_str((item.get("companyDetails") or {}).get("companyName")) or _str(misc.get("clientName"))
               or "Undisclosed company")
    html = misc.get("jobDesc") if isinstance(misc.get("jobDesc"), str) else ""
    description = strip_html(html)
    links = _HREF.findall(html)
    kind, form_url, reply_to = classify(description, links)
    mail_id = _str(item.get("mailId")) or None
    location = _str(details.get("jobLocation"))
    exp = details.get("jobExperience") or {}
    skills = tuple(s.strip() for s in _str(details.get("jobKeySkills")).split(",") if s.strip())
    return JobPosting(
        portal="naukri",
        portal_job_id=str(raw_id).strip(),
        title=title,
        company=company,
        url=INBOX_URL,
        posted_at=_posted_at(item.get("dateTime")),
        location_text=location,
        work_mode=parse_work_mode(_str(details.get("workMode"))) or parse_work_mode(location),
        exp_min=_int(exp.get("minimum")),
        exp_max=_int(exp.get("maximum")),
        salary_text=_salary_text(details, misc),
        skills=skills,
        description=description,
        invite=InviteInfo(kind=kind, source="pro" if str(item.get("powerNvite")) == "1" else "nvite",
                          form_url=form_url, message=description, reply_to=reply_to, mail_id=mail_id),
    )


def parse_invites(body: dict, now: datetime) -> list[JobPosting]:
    """Unapplied recruiter invites from the inbox list response. `now` is the scan time (unused today:
    an unparsable date is None, never "now"). One oddly shaped item never aborts the rest."""
    inbox = ((body or {}).get("successResponse") or {}).get("inbox") or []
    postings: list[JobPosting] = []
    for item in inbox:
        try:
            posting = _parse_invite(item) if isinstance(item, dict) else None
        except Exception:
            posting = None
        if posting is not None:
            postings.append(posting)
    return postings

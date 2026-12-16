"""An AI draft of a recruiter email for one job, for the owner to read, edit and send.

The AI sees the job post and the resume only. It writes [[Detail]] blanks for anything the post asks for
(current CTC, notice period...), and the blanks are filled here from the answer bank, on this Mac: bank
values never reach the AI, and it can't invent a number. Blanks the bank can't fill come back as `missing`
for the owner to type (and, on send, are saved to the bank)."""
from __future__ import annotations

import json
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from .ai import AIClient
from .answers import AnswerBank, Question, get_owner_name, value_for
from .fit import for_session
from .models import AnswerEntry, Application, Job
from .portals.text import extract_emails

BLANK = re.compile(r"\[\[\s*([^\[\]\n]{2,60}?)\s*\]\]")
NAME_BLANKS = ("full name", "name", "your name", "candidate name")

SYSTEM = """You write a short, professional email from a job candidate to a recruiter, applying for a job from a post.
Rules:
- Plain text, 60 to 140 words, warm and direct. Mention the resume is attached.
- Use only facts from the resume. Never invent experience, numbers or skills.
- If the post lists several roles, choose the ONE that best fits the resume and name it in the subject and body.
- Do NOT write a greeting line with a person's name unless the post gives it, do NOT write a sign-off or a name
  at the end, and do NOT write any personal details (CTC, notice period, phone, location): the app adds those.
- In "details", list only the personal details the post explicitly asks applicants to send, using these names
  where they fit: Current CTC, Expected CTC, Notice period, Total experience, Current location, Phone number,
  LinkedIn profile. An empty list when the post asks for none.
Reply only with JSON: {"role": "...", "subject": "...", "body": "...", "details": ["Current CTC", ...]}"""

_SIGNOFF = re.compile(r"^\s*(best regards|warm regards|kind regards|regards|thanks|thank you|sincerely|best)[,.!]?\s*$", re.I)


def _clean_body(body: str) -> str:
    """The model's message without any sign-off, name blanks or detail lines it wrote anyway."""
    lines = body.strip().splitlines()
    cut = next((i for i in range(len(lines) - 1, -1, -1) if _SIGNOFF.match(lines[i])), None)
    if cut is not None and cut >= len(lines) - 3:
        lines = lines[:cut]
    keep = [ln for ln in lines if "[[" not in ln and not re.match(r"\s*detail name\b", ln, re.I)]
    return "\n".join(keep).strip()


# A detail counts only when the post itself mentions it (the small model lists extras otherwise).
_MENTIONED = {
    "current ctc": r"\bctc\b|salary|compensation|package|\bcurrent\b", "expected ctc": r"expected|\bectc\b",
    "notice period": r"notice|joining|join", "total experience": r"experience|\bexp\b|\byoe\b|years",
    "current location": r"location|located|based|city", "phone number": r"phone|mobile|contact number|whatsapp",
    "linkedin profile": r"linkedin",
}


def _in_post(detail: str, post: str) -> bool:
    rx = _MENTIONED.get(detail.lower())
    if rx is not None:
        return re.search(rx, post, re.I) is not None
    return any(len(w) > 3 and re.search(rf"\b{re.escape(w)}", post, re.I) for w in detail.split())


def _details(asked: object, post: str = "") -> list[str]:
    """Short detail names (no numbers, a few words) that the post mentions; anything else is dropped."""
    out: list[str] = []
    for d in asked if isinstance(asked, list) else []:
        d = " ".join(str(d).split()).strip(" :")
        if 2 <= len(d) <= 40 and len(d.split()) <= 4 and not re.search(r"\d|\[|\]|not specified", d, re.I) \
                and d.lower() not in [o.lower() for o in out] and (not post or _in_post(d, post)):
            out.append(d)
    return out[:8]


def addresses(job: Job) -> list[str]:
    """Where a mail for this job may go: the posting's addresses, a mail invite's reply-to, and any address
    written in the post itself (a LinkedIn post often names several), first seen first."""
    found = [*(job.emails or []), job.invite_reply_to or "", *extract_emails(job.invite_message or ""),
             *extract_emails(job.description or "")]
    out: list[str] = []
    for e in found:
        e = (e or "").strip()
        if "@" in e and e.lower() not in [o.lower() for o in out]:
            out.append(e)
    return out


class DraftError(Exception):
    pass


def _parse(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    try:
        data = json.loads(text[start:end + 1]) if start >= 0 < end else None
    except ValueError:
        data = None
    if not isinstance(data, dict) or not str(data.get("body", "")).strip():
        raise DraftError("The AI's reply couldn't be read; try Rewrite")
    return data


def fill_blanks(session: Session, body: str) -> tuple[str, list[str]]:
    """Fill [[Detail]] blanks from the answer bank (and the owner's name); the rest stay, listed as missing."""
    bank = AnswerBank(list(session.scalars(select(AnswerEntry))))
    name = get_owner_name(session)
    missing: list[str] = []

    def fill(m: re.Match) -> str:
        label = m.group(1).strip()
        if label.lower() in NAME_BLANKS and name:
            return name
        entry = bank.match(Question(label))
        resolved = value_for(entry, Question(label)) if entry is not None else None
        if resolved is not None and isinstance(resolved.value, str) and resolved.value.strip():
            return resolved.value.strip()
        if label not in missing:
            missing.append(label)
        return f"[[{label}]]"

    return BLANK.sub(fill, body), missing


async def draft(session: Session, app: Application, client: AIClient) -> dict:
    """{"to_options", "to_addr", "subject", "body", "role", "missing"} for the owner to edit."""
    job = app.job
    post = (job.invite_message or job.description or "").strip()
    resume, _ = for_session(session)
    if not post:
        raise DraftError("This job has no post text to write from")
    reply = await client.complete(SYSTEM, f"Job post ({job.company}):\n{post[:4000]}\n\nResume:\n{resume[:4000]}")
    data = _parse(reply)
    message = _clean_body(str(data["body"]))
    if len(message.split()) < 15:
        raise DraftError("The AI's draft came out too short; try Rewrite")
    details = _details(data.get("details"), post)
    lines = [message, ""]
    if details:  # the app writes the detail lines and the sign-off, so their shape never depends on the model
        lines += [f"{d}: [[{d}]]" for d in details] + [""]
    lines += ["Regards,", "[[Full name]]"]
    body, missing = fill_blanks(session, "\n".join(lines))
    emails = addresses(job)
    subject = " ".join(str(data.get("subject") or f"Application for {data.get('role') or job.title}").split())
    return {"to_options": emails, "to_addr": emails[0] if emails else "", "subject": subject[:200], "body": body,
            "role": str(data.get("role") or job.title)[:200], "missing": missing}

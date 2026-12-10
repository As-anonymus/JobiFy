"""AI resume tailoring: prompt, reply validation, truth check, change detection and PDF rendering."""
from __future__ import annotations

import difflib
import io
import json
import re
from pathlib import Path

from html import escape
from pydantic import BaseModel, Field, ValidationError

DEFAULT_TAILOR_PROMPT = """You tailor a resume to one job description. Rules:
1. Use ONLY facts in the resume. Never add employers, titles, dates, degrees, certifications, skills, tools or numbers that are not in it.
2. You may reorder sections and bullets, reword bullets to use the job description's terms where they are true, cut less relevant bullets, and rewrite the summary.
3. Keep it to one page: at most 4 bullets per role, each under 30 words.
4. Keep the candidate's name and contact details exactly as given.
Return only JSON in this shape: {"name": str, "contact": [str], "summary": str, "sections": [{"title": str, "items": [{"heading": str, "subheading": str, "dates": str, "bullets": [str]}]}]}"""

INVALID_REPLY = "AI reply wasn't a valid resume — try again"
LONGER_THAN_ONE_PAGE = "Longer than one page"
FONT_SIZES = (10.5, 9.5)
MAX_JOB_CHARS = 8000
TEMPLATE = Path(__file__).with_name("templates") / "resume.html"


class TailorError(Exception):
    """Safe to show to the owner."""


class Item(BaseModel):
    heading: str = ""
    subheading: str | None = None
    dates: str | None = None
    bullets: list[str] = Field(default_factory=list)


class Section(BaseModel):
    title: str
    items: list[Item] = Field(default_factory=list)


class ResumeDoc(BaseModel):
    name: str
    contact: list[str] = Field(default_factory=list)
    summary: str | None = None
    sections: list[Section] = Field(default_factory=list)


def extract_text(pdf: Path | bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(pdf) if isinstance(pdf, bytes) else str(pdf))
    return "\n".join((page.extract_text() or "") for page in reader.pages).strip()


def page_count(pdf: bytes) -> int:
    from pypdf import PdfReader

    return len(PdfReader(io.BytesIO(pdf)).pages)


def build_messages(prompt: str, resume_text: str, job) -> tuple[str, str]:
    description = (job.description or "")[:MAX_JOB_CHARS]
    user = (f"RESUME:\n{resume_text}\n\nJOB: {job.title} at {job.company}\n\nJOB DESCRIPTION:\n{description}\n\n"
            "Return only the JSON for the tailored resume.")
    return prompt, user


def parse_doc(reply: str) -> ResumeDoc:
    text = (reply or "").strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S | re.I)
    if fenced:
        text = fenced.group(1).strip()
    try:
        try:
            data = json.loads(text)
        except ValueError:
            start, end = text.find("{"), text.rfind("}")
            if start < 0 or end <= start:
                raise
            data = json.loads(text[start:end + 1])
        return ResumeDoc.model_validate(data)
    except (ValueError, ValidationError, TypeError):
        raise TailorError(INVALID_REPLY) from None


_NUMBER = re.compile(r"\d[\d,.]*\d%?|\d%?")
_NAME = re.compile(r"\b[A-Z][\w&.+#-]*(?:[ \t]+[A-Z][\w&.+#-]*)+")


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text).casefold()


def _tailored_text(doc: ResumeDoc) -> list[str]:
    parts = [doc.summary or ""]
    for section in doc.sections:
        for item in section.items:
            parts += [item.heading, item.subheading or "", item.dates or "", *item.bullets]
    return [p for p in parts if p]


def unsupported(original_text: str, doc: ResumeDoc) -> list[str]:
    """Numbers, years, % figures and capitalised multi-word names in the tailored text that the original lacks."""
    haystack = _norm(original_text)
    out: list[str] = []
    for part in _tailored_text(doc):
        for kind, pattern in (("number", _NUMBER), ("name", _NAME)):
            for match in pattern.finditer(part):
                found = match.group(0).strip(".,")
                message = f"New {kind}: {found}"
                if _norm(found) not in haystack and message not in out:
                    out.append(message)
    return out


def _windows(original_text: str) -> list[str]:
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in original_text.splitlines()]
    lines = [ln for ln in lines if ln]
    return [" ".join(lines[i:i + n]) for i in range(len(lines)) for n in (1, 2, 3) if i + n <= len(lines)]


def _ratio(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a.casefold(), b.casefold(), autojunk=False).ratio()


def changed_bullets(original_text: str, doc: ResumeDoc) -> list[dict]:
    """Summary and bullets that differ from the original (difflib ratio < 0.9), with the closest original text."""
    windows = _windows(original_text)
    candidates = ([doc.summary] if doc.summary else []) + [b for s in doc.sections for i in s.items for b in i.bullets]
    changed = []
    for text in candidates:
        best, best_ratio = None, 0.0
        for window in windows:
            if (r := _ratio(text, window)) > best_ratio:
                best, best_ratio = window, r
        if best_ratio < 0.9:
            changed.append({"before": best if best_ratio >= 0.5 else None, "after": text})
    return changed


def render_html(doc: ResumeDoc, font_pt: float) -> str:
    e = escape
    body = [f"<h1>{e(doc.name)}</h1>"]
    if doc.contact:
        body.append(f'<p class="contact">{e(" | ".join(doc.contact))}</p>')
    if doc.summary:
        body.append(f"<h2>Summary</h2><p>{e(doc.summary)}</p>")
    for section in doc.sections:
        body.append(f"<h2>{e(section.title)}</h2>")
        for item in section.items:
            body.append('<div class="item">')
            if item.heading:
                body.append(f'<p class="head">{e(item.heading)}</p>')
            if item.subheading:
                body.append(f'<p class="sub">{e(item.subheading)}</p>')
            if item.dates:
                body.append(f'<p class="dates">{e(item.dates)}</p>')
            if item.bullets:
                body.append("<ul>" + "".join(f"<li>{e(b)}</li>" for b in item.bullets) + "</ul>")
            body.append("</div>")
    return TEMPLATE.read_text(encoding="utf-8").replace("__FONT__", f"{font_pt:g}").replace("__BODY__", "\n".join(body))


async def render_pdf(doc: ResumeDoc, browser) -> bytes:
    """A4 PDF via Chrome. `browser` is a Playwright Browser (a context separate from the portal profiles).
    One page: if the first layout overflows, step the font down once and keep the result."""
    context = await browser.new_context()
    try:
        page = await context.new_page()
        pdf = b""
        for size in FONT_SIZES:
            await page.set_content(render_html(doc, size))
            pdf = await page.pdf(format="A4", prefer_css_page_size=True, print_background=False)
            if page_count(pdf) <= 1:
                break
        return pdf
    finally:
        await context.close()

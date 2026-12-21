import html
import re
from html.parser import HTMLParser

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_BAD_LOCAL = ("noreply", "no-reply", "donotreply")
_BAD_DOMAINS = {"naukri.com", "infoedge.com"}


class _Stripper(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)

    def handle_starttag(self, tag, attrs) -> None:
        if tag in ("br", "p", "div", "li"):
            self.parts.append(" ")

    def handle_endtag(self, tag) -> None:
        if tag in ("p", "div", "li"):
            self.parts.append(" ")


def strip_html(html: str) -> str:
    s = _Stripper()
    s.feed(html or "")
    s.close()
    return re.sub(r"\s+", " ", "".join(s.parts)).strip()


def extract_emails(text: str) -> tuple[str, ...]:
    seen: dict[str, None] = {}
    for m in _EMAIL_RE.findall(strip_html(text)):
        email = m.lower().rstrip(".")
        local, _, domain = email.partition("@")
        if local.startswith(_BAD_LOCAL) or domain in _BAD_DOMAINS:
            continue
        seen.setdefault(email)
    return tuple(seen)


def parse_exp_range(label: str) -> tuple[int | None, int | None]:
    s = (label or "").strip().lower()
    if not s:
        return (None, None)
    if "fresher" in s:
        return (0, 0)
    m = re.search(r"(\d+)\s*(?:-|\u2013|\u2014|to)\s*(\d+)", s)
    if m:
        return (int(m.group(1)), int(m.group(2)))
    m = re.search(r"(\d+)\s*\+", s)
    if m:
        return (int(m.group(1)), None)
    return (None, None)


_YRS = r"(?:years?|yrs?)"
_DASH = r"(?:-|\u2013|\u2014|to)"
# "Experience: 6-12 Years", "Experience - 10-14 Years", "experience of 5+ years"
_EXP_LABEL_RE = re.compile(
    rf"\bexp(?:erience)?\b[^.\n\d]{{0,25}}?(\d{{1,4}})\s*(\+|{_DASH}\s*(\d{{1,2}}))?\s*\+?\s*{_YRS}\b", re.I)
# "10+ years of experience", "4 to 27 years experience", "2 to 4 years of relevant Data Science experience"
_YRS_EXP_RE = re.compile(
    rf"(\d{{1,4}})\s*(\+|{_DASH}\s*(\d{{1,2}}))?\s*\+?\s*{_YRS}\b(?:\s+[\w-]+){{0,5}}?\s+(?:experience|exp)\b", re.I)


def _lost_dash(digits: str) -> tuple[int, int] | None:
    """A lone experience figure above 20 is a range whose dash was lost ("68" → 6-8, "1014" → 10-14):
    the split with the largest lower bound that still reads as a range."""
    best = None
    for k in range(1, len(digits)):
        lo, hi = int(digits[:k]), int(digits[k:])
        if digits[k] != "0" and lo < hi <= 40 and lo <= 20:
            best = (lo, hi)
    return best


def exp_from_text(text: str) -> tuple[int | None, int | None]:
    """The overall experience a description asks for, when it says so plainly: a labelled
    "Experience: 6-12 years", else the first "N+ / N-M years ... experience". (None, None) otherwise.
    Numbers must sit next to "years" and "experience", so "25+ years of history" never counts. A lone
    figure above 20 ("68 years") is read as a range with its dash lost (6-8); "25+" stays 25+."""
    for rx in (_EXP_LABEL_RE, _YRS_EXP_RE):
        m = rx.search(text or "")
        if m:
            lo = int(m.group(1))
            hi = int(m.group(3)) if m.group(3) else None
            if lo > 20 and m.group(2) is None:  # owner's rule: a lone figure above 20 lost its dash
                split = _lost_dash(m.group(1))
                if split is None:
                    continue
                return split
            if lo > 40 or (hi is not None and (hi < lo or hi > 50)):
                continue
            return lo, hi
    return None, None


def parse_work_mode(location_label: str) -> str | None:
    s = (location_label or "").lower()
    if "hybrid" in s:
        return "hybrid"
    if "remote" in s or "work from home" in s:
        return "remote"
    return None


_HIDDEN = re.compile(r"(?is)<(head|style|script|title)\b[^>]*>.*?</\1\s*>")
_HTML_TAG = re.compile(r"(?i)<(html|body|div|table|tr|td|p|br|span|a|img|font)\b[^<>]*>")
_BLOCK_END = re.compile(r"(?i)<br\s*/?>|</(?:div|p|li|tr|td|table|h\d)\s*>")


def html_text(body: str) -> str:
    """An email's readable words: HTML (Naukri's mails have no plain part) as one line per block, with the
    head, styles and scripts left out. Plain text comes back with its entities (&nbsp;, &amp;) decoded.
    The whole body is looked at: some senders start with plain words and put the HTML after (Thales, 2026-12-21)."""
    if not _HTML_TAG.search(body or ""):
        return html.unescape(body or "")
    lines = (strip_html(part) for part in _BLOCK_END.split(_HIDDEN.sub(" ", body)))
    return "\n".join(line for line in lines if line)

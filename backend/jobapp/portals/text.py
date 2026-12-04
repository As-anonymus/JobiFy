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


def parse_work_mode(location_label: str) -> str | None:
    s = (location_label or "").lower()
    if "hybrid" in s:
        return "hybrid"
    if "remote" in s or "work from home" in s:
        return "remote"
    return None

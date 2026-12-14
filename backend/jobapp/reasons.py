"""Short, plain reasons for the app's cards. Browser automation errors arrive with a multi-line
"Call log" meant for debugging; the owner sees one sentence, and the full text goes to the server log."""
import re

MAX_CHARS = 160
STOPPED = re.compile(r"^(Stopped after \d+ failures in a row: )(.*)$", re.S)
UNEXPECTED = "Unexpected error: "
# (pattern in the raw text, what the owner reads), first match wins
PLAIN = (
    (re.compile(r"ERR_INTERNET_DISCONNECTED|ERR_NETWORK_CHANGED|ERR_NAME_NOT_RESOLVED"), "No internet connection"),
    (re.compile(r"has been closed"), "The browser window closed before the apply finished"),
    (re.compile(r"\.click: Timeout \d+ms exceeded"),
     "A button on the page couldn't be clicked (something covered it or it didn't respond)"),
    (re.compile(r"Timeout \d+ms exceeded"), "The page didn't respond in time"),
)


def plain_reason(reason: str | None) -> str:
    """One readable line of at most MAX_CHARS for a failure reason."""
    if not reason:
        return ""
    m = STOPPED.match(reason)
    if m:
        return _cut(m.group(1) + _plain(m.group(2)))
    return _cut(_plain(reason))


def _plain(text: str) -> str:
    for pattern, plain in PLAIN:
        if pattern.search(text):
            return plain
    return text.split("\n", 1)[0].strip()


def _cut(text: str) -> str:
    return text if len(text) <= MAX_CHARS else text[: MAX_CHARS - 1].rstrip() + "…"

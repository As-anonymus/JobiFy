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
    (re.compile(r"response \(HTTP (50[234])\)"), "The site's servers were busy (HTTP {0})"),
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
        if m := pattern.search(text):
            return plain.format(*m.groups())
    return text.split("\n", 1)[0].strip()


def _cut(text: str) -> str:
    return text if len(text) <= MAX_CHARS else text[: MAX_CHARS - 1].rstrip() + "…"


# What to do with a failure (docs/superpowers/specs/2026-12-14-graceful-failures-design.md):
# temporary → retried quietly later; needs_you → Needs answer; not_applicable → Skipped; broken → Failed.
SUBMITTED = re.compile(r"^Submitted\b")  # may already be out: never retried automatically
TEMPORARY = re.compile(
    r"ERR_(INTERNET_DISCONNECTED|NETWORK_CHANGED|NAME_NOT_RESOLVED|CONNECTION_\w+|TIMED_OUT)|"
    r"page\.goto: Timeout \d+ms exceeded|^Apply took longer than|^No apply response|has been closed|"
    # The site's servers overloaded (bad gateway, unavailable, gateway timeout): a retry re-reads the job page
    # first, so an apply that did go through is seen as Applied there, never sent twice.
    r"response \(HTTP 50[234]\)", re.I)
NEEDS_YOU = re.compile(r"^[^:\n]{1,80} needs: |^Workday sign-in failed|^An account for the owner's email")
NOT_APPLICABLE = re.compile(r"^Not Easy Apply$")


# LinkedIn's robot can time out or lose its browser after the Submit click without saying "Submitted":
# there only a job page that never opened is safe to retry.
LINKEDIN_TEMPORARY = re.compile(r"^Could not open the job page")


def failure_kind(reason: str | None, portal: str | None = None) -> str:
    """temporary | needs_you | not_applicable | broken, read from a failed apply's raw reason."""
    reason = reason or ""
    if SUBMITTED.search(reason):
        return "broken"
    if TEMPORARY.search(reason):
        if portal == "linkedin" and not LINKEDIN_TEMPORARY.search(reason):
            return "broken"
        return "temporary"
    if NEEDS_YOU.search(reason):
        return "needs_you"
    if NOT_APPLICABLE.search(reason):
        return "not_applicable"
    return "broken"

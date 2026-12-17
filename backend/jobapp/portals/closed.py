"""Spotting a job the employer has closed: no Apply button, and the page says it no longer takes
applications. Such a job is skipped (never retried or handed to the owner), not failed."""
from __future__ import annotations

import re

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page

CLOSED_REASON = "Job closed — no longer accepting applications"

# Only read when the Apply button is missing, so a phrase elsewhere on the page can at worst turn a
# failure into a skip. LinkedIn: "No longer accepting applications"; Naukri / others: expired wording.
CLOSED_RE = re.compile(
    r"no longer accepting applications"
    r"|(?:this|the) (?:job|position|posting|role|vacancy)(?: posting)? (?:is|has) (?:no longer available|expired|been closed|closed|been filled)"
    r"|job (?:has )?expired"
    # Naukri: "Job you are looking for is expired." (the link lands on a search list)
    r"|(?:job|position|posting|role|vacancy)\b[^.!?]{0,40}?\bis (?:now )?expired"
    # Workday and others: a taken-down job's link
    r"|(?:job|page|posting) you are looking for (?:does ?n[o']t|does not|no longer) exists?"
    r"|applications? (?:are |is )?(?:now )?closed",
    re.IGNORECASE,
)
TEXT_MS = 3000


async def page_says_closed(page: Page) -> bool:
    try:
        text = await page.locator("body").inner_text(timeout=TEXT_MS)
    except PlaywrightError:
        return False
    return bool(CLOSED_RE.search(" ".join(text.split())))


# Review jobs a sweep may close: not yet applied to, not mid-apply.
CLOSABLE_STATUSES = ("matched", "queued", "needs_answer")


def close_application(session, app, now, source: str) -> None:
    """Move a Review job the employer has taken down to Skipped, with the reason and an event."""
    from jobapp.models import ApplicationEvent

    app.status, app.last_error, app.updated_at = "skipped", CLOSED_REASON, now
    session.add(ApplicationEvent(application_id=app.id, kind="skipped", source=source,
                                 detail=CLOSED_REASON, at=now))

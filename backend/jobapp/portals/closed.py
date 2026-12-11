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

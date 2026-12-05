"""Browser tests for applying to an inbox invite: the same throwaway headless Chrome and fixtures as
test_apply_browser.py, with a stand-in inbox page (card -> details pane -> Apply) in front of the
recorded apply/respond JSON. Nothing here touches live Naukri."""
import json
from types import SimpleNamespace

import pytest

import jobapp.portals.naukri.adapter as adapter_mod
from jobapp.answers import AnswerBank
from jobapp.portals.naukri import selectors as S
from test_apply_browser import (  # noqa: F401  (context is a fixture)
    CHATBOT_JOB_ID, INSTANT_JOB_ID, FakeNaukri, SIMULATOR_JS, adapter, context, fixture, fixture_body, number_entry,
    open_pages,
)

pytestmark = pytest.mark.browser

MAIL_ID = "0123456789abcdef0123456789abcdef"
OTHER_ID = "fedcba9876543210fedcba9876543210"

# Same stand-in page script, with Apply as a delegated click on the pane's button; like Naukri, a rejected
# apply (applyStatus not 200) stays on the page instead of going to the confirmation.
INBOX_JS = (SIMULATOR_JS.replace("} else if (body.applyStatus) {",
                                 "} else if (body.applyStatus && Object.values(body.applyStatus).every(s => s === 200)) {")
            .replace("const btn = document.getElementById('apply-button');", "const btn = document;")
            .replace("btn.addEventListener('click', async () => {",
                     "btn.addEventListener('click', async (e) => { if (!e.target.closest('button.apply-btn')) return;"))


def pane_html(title="Data Scientist", company="Acme Health", button="Apply") -> str:
    return (f'<section class="card-details-container"><div class="job-right-section"><div class="job-head-section">'
            f'<span class="title">{title}</span><span class="company-name">{company}</span></div></div>'
            f'<div class="action-panel"><button class="apply-btn">{button}</button>'
            f'<button class="not-interested">Not interested</button></div></section>')


def inbox_page(cards=(MAIL_ID,), button="Apply", tag="", pane=None, stale=None) -> str:
    """`pane` is what clicking a card shows (default: this job's); `stale` is a pane already on the page."""
    card_html = "".join(f'<div id="{c}" class="inbox-company-card" onclick="openPane()">{tag}Title</div>' for c in cards)
    shown = pane if pane is not None else pane_html(button=button)
    return (f"<html><body><div class='inbox-card-wrapper'>{card_html}</div>"
            f"<div id='slot'>{stale or ''}</div>"
            f"<script>function openPane() {{ document.getElementById('slot').innerHTML = {json.dumps(shown)}; }}</script>"
            f"<template id='drawer'>{fixture('chatbot_drawer_1_loading.html')}</template>"
            f"<script>{INBOX_JS}</script></body></html>")


class FakeInbox(FakeNaukri):
    def __init__(self, job_id, page_html, **kw):
        super().__init__(job_id, **kw)
        self.inbox_html = page_html
        self.inbox_loads = 0

    async def handle(self, route):
        if route.request.url == S.INBOX_URL:
            self.inbox_loads += 1
            await route.fulfill(content_type="text/html", body=self.inbox_html)
        else:
            await super().handle(route)


def invite_job(job_id, mail_id=MAIL_ID):
    return SimpleNamespace(url=S.INBOX_URL, portal_job_id=job_id, title="Data Scientist", company="Acme Health",
                           invite_mail_id=mail_id)


async def test_invite_applied_through_chatbot(context):
    site = FakeInbox(CHATBOT_JOB_ID, inbox_page(cards=(OTHER_ID, MAIL_ID)), apply_body=fixture_body("apply_chatbot.json"),
                     responds=[fixture_body(n) for n in ("respond_q2.json", "respond_q3.json", "respond_done.json")])
    await site.install(context)
    bank = AnswerBank([number_entry(1, "python", "5"), number_entry(2, "sql", "4"), number_entry(3, "aws", "2")])
    r = await adapter(context).apply(invite_job(CHATBOT_JOB_ID), bank)
    assert r.outcome == "applied", r.reason
    assert site.sent_answers == ["5", "4", "2"] and site.apply_posts == 1 and r.used_entry_ids == (1, 2, 3)
    assert open_pages(context) == []


async def test_invite_instant_apply(context):
    site = FakeInbox(INSTANT_JOB_ID, inbox_page(), apply_body=fixture_body("apply_instant.json"))
    await site.install(context)
    r = await adapter(context).apply(invite_job(INSTANT_JOB_ID), AnswerBank([]))
    assert r.outcome == "applied" and site.apply_posts == 1, r.reason


async def test_invite_card_missing_fails(context, monkeypatch):
    monkeypatch.setattr(adapter_mod, "TIMEOUT_MS", 1_500)
    site = FakeInbox(CHATBOT_JOB_ID, inbox_page(cards=(OTHER_ID,)), apply_body=fixture_body("apply_chatbot.json"))
    await site.install(context)
    r = await adapter(context).apply(invite_job(CHATBOT_JOB_ID), AnswerBank([]))
    assert r.outcome == "failed" and r.reason == "Invite not found in the Naukri inbox"
    assert site.apply_posts == 0 and r.screenshot
    assert open_pages(context) == []


@pytest.mark.parametrize("variant", ["tag", "button"])
async def test_invite_already_applied(context, variant):
    html = inbox_page(tag='<span class="apply tag">Applied</span>') if variant == "tag" else inbox_page(button="Applied")
    site = FakeInbox(CHATBOT_JOB_ID, html, apply_body=fixture_body("apply_chatbot.json"))
    await site.install(context)
    r = await adapter(context).apply(invite_job(CHATBOT_JOB_ID), AnswerBank([]))
    assert r.outcome == "applied" and site.apply_posts == 0


async def test_invite_button_missing_or_unexpected_text(context):
    site = FakeInbox(CHATBOT_JOB_ID, inbox_page(button="Save for later"), apply_body=fixture_body("apply_chatbot.json"))
    await site.install(context)
    r = await adapter(context).apply(invite_job(CHATBOT_JOB_ID), AnswerBank([]))
    assert r.outcome == "failed" and r.reason == "Apply button says 'Save for later'" and site.apply_posts == 0


async def test_invite_bad_mail_id_rejected_without_navigating(context):
    site = FakeInbox(CHATBOT_JOB_ID, inbox_page(), apply_body=fixture_body("apply_chatbot.json"))
    await site.install(context)
    for bad in ('x"] , div[id="y', "ABCDEF0123456789ABCDEF", "abc123"):
        r = await adapter(context).apply(invite_job(CHATBOT_JOB_ID, bad), AnswerBank([]))
        assert r.outcome == "failed", bad
    assert site.inbox_loads == 0 and site.apply_posts == 0


async def test_invite_rejected_apply_is_failed_not_applied(context):
    # The final apply POST answered 406 + validationError (seen live): never recorded as applied.
    body = {"applyStatus": {INSTANT_JOB_ID: 406},
            "jobs": [{"jobId": INSTANT_JOB_ID, "validationError": [{"field": "q", "customErrorCode": 288,
                                                                      "message": "The field is mandatory."}]}]}
    site = FakeInbox(INSTANT_JOB_ID, inbox_page(), apply_body=body)
    await site.install(context)
    r = await adapter(context).apply(invite_job(INSTANT_JOB_ID), AnswerBank([]))
    assert r.outcome == "failed" and r.reason == "Naukri rejected the application (406): The field is mandatory."


async def test_job_without_mail_id_still_uses_the_job_page(context):
    site = FakeNaukri(INSTANT_JOB_ID, apply_body=fixture_body("apply_instant.json"))
    await site.install(context)
    job = SimpleNamespace(url=f"https://www.naukri.com/job-listings-data-scientist-{INSTANT_JOB_ID}",
                          portal_job_id=INSTANT_JOB_ID, title="Data Scientist", invite_mail_id=None)
    r = await adapter(context).apply(job, AnswerBank([]))
    assert r.outcome == "applied" and site.apply_posts == 1


async def test_stale_pane_for_another_job_fails_without_click_or_post(context, monkeypatch):
    monkeypatch.setattr(adapter_mod, "TIMEOUT_MS", 1_500)
    other = pane_html(title="Plumber", company="Other Co")
    # A pane for another job is already showing and clicking the card never changes it.
    site = FakeInbox(CHATBOT_JOB_ID, inbox_page(stale=other, pane=other), apply_body=fixture_body("apply_chatbot.json"))
    await site.install(context)
    r = await adapter(context).apply(invite_job(CHATBOT_JOB_ID), AnswerBank([]))
    assert r.outcome == "failed" and r.reason == "Invite pane did not show this job"
    assert site.apply_posts == 0


async def test_pane_updating_to_this_job_after_the_click_proceeds(context):
    site = FakeInbox(INSTANT_JOB_ID, inbox_page(stale=pane_html(title="Plumber", company="Other Co")),
                     apply_body=fixture_body("apply_instant.json"))
    await site.install(context)
    r = await adapter(context).apply(invite_job(INSTANT_JOB_ID), AnswerBank([]))
    assert r.outcome == "applied" and site.apply_posts == 1, r.reason


async def test_pane_company_must_match_unless_undisclosed(context, monkeypatch):
    monkeypatch.setattr(adapter_mod, "TIMEOUT_MS", 1_500)
    wrong = pane_html(company="Someone Else")
    site = FakeInbox(INSTANT_JOB_ID, inbox_page(pane=wrong), apply_body=fixture_body("apply_instant.json"))
    await site.install(context)
    r = await adapter(context).apply(invite_job(INSTANT_JOB_ID), AnswerBank([]))
    assert r.outcome == "failed" and r.reason == "Invite pane did not show this job" and site.apply_posts == 0
    job = invite_job(INSTANT_JOB_ID)
    job.company = "Undisclosed company"
    r = await adapter(context).apply(job, AnswerBank([]))
    assert r.outcome == "applied" and site.apply_posts == 1, r.reason
